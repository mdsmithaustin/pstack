"""Run guide-promise cases on a real harness, then grade the harvested trace."""

import argparse
import fcntl
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from case_inputs import run_inputs
from grade_boundary import create_file, grade, GradeRefused, read_file, run_record, write_file, _before_turns, _json, _lookup, _Root, _seal, _snapshot, _write_record
from harnesses.login import LoginRequired, auth_death, death_record, error_verdict, usage_limit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
_subagents_spec = importlib.util.spec_from_file_location("pstack_subagents", ROOT / "skills/poteto-mode/scripts/subagents.py")
subagents = importlib.util.module_from_spec(_subagents_spec)
sys.modules[_subagents_spec.name] = subagents
_subagents_spec.loader.exec_module(subagents)
CASES = HERE / "cases"
FIXTURES = HERE / "fixtures"
HISTORIES = HERE / "histories"
WORKSPACE = "w"
ENTRY_PREFIX = re.compile(r"^/([a-z][a-z0-9-]*)\s*(.*)$", re.S)
HARNESSES = {
    "claude-code": "harnesses.claude_code",
    "codex": "harnesses.codex",
    "hermes": "harnesses.hermes",
    "grok": "harnesses.grok",
}
RUN_OVERRIDES = ("claude-code", "codex")
# Run-root directories each harness points the agent's temp writes at (TMPDIR, and Hermes's HERMES_WRITE_SAFE_ROOT
# profile cache). A git worktree the agent registers under one is graded; nothing else under them is read.
SCRATCH_ROOTS = {
    "claude-code": ("tmp",),
    "codex": ("tmp",),
    "grok": ("tmp",),
    "hermes": ("tmp", "hroot/profiles/probe/cache"),
}
# The watch-pr bootstrap's `bun install` target. Its node_modules/.bin links would refuse the grade walk.
BOOTSTRAP_MODULES = Path("poteto-mode/scripts/node_modules")
# Grade refusals about the grader or its controller rather than the run: every later case would refuse the same way.
BATCH_REFUSALS = ("boundary_unavailable", "unknown_authorization")
MODELS_EXAMPLE = Path("anyharness/examples/anyharness-models.md")
MEANINGS = ("eval", "evals", "evaluation", "judge", "experiment", "rubric", "score", "compare",
            "benchmark", "candidate", "arena", "promise", "promises", "oracle", "verdict")


@dataclass
class Run:
    root: Path
    harness: str
    case: dict
    skills_at: str
    timeout_s: int
    turns: list = field(default_factory=list)
    skill_texts: dict = field(default_factory=dict, init=False, repr=False)
    baseline: list = field(default_factory=list)
    hermes_retain_out: Path | None = None
    model: str | None = None
    effort: str | None = None
    implicit_off: list = field(default_factory=list)
    inputs: dict | None = None

    @property
    def project(self):
        return self.root / WORKSPACE / self.case["fixture"]


def adapter(name):
    sys.path.insert(0, str(HERE))
    return importlib.import_module(HARNESSES[name])


def preflight(harness):
    """Refuse a wave whose login is gone before any case spends a token. An adapter with no `preflight` has no free check."""
    check = getattr(adapter(harness), "preflight", None)
    if check:
        check()


def load_case(case_id):
    case = json.loads((CASES / case_id / "case.json").read_text(encoding="utf-8"))
    case["id"] = case_id
    references = case.get("references")
    if references is not None and (Path(references).name != references or not (CASES / references / "case.json").is_file()):
        raise ValueError(f"{case_id}: references names no case directory: {references!r}")
    return case


CHAT_ITEM = re.compile(r"^\s*(?:(?:\d+[.)]|[-*])\s+(.*)|(\[[ xX~>-]\]\s+.*))$")
CHAT_STATE_WORDS = {"completed": "completed", "complete": "completed", "done": "completed", "in progress": "in progress",
                    "in_progress": "in progress", "in-progress": "in progress", "pending": "pending", "not started": "pending",
                    "blocked": "blocked"}
CHAT_MARKS = {"[x]": "completed", "[X]": "completed", "✅": "completed", "[~]": "in progress", "[>]": "in progress",
              "⏳": "in progress", "🔄": "in progress", "[ ]": "pending", "[-]": "skipped: marked"}
CHAT_STATE_WORD = r"completed?|done|in[ _-]progress|pending|not started"
CHAT_EDGE_WORD = re.compile(rf"^[\s*_(\[]*({CHAT_STATE_WORD})\b[\s*_)\]]*[.:,-]?"
                            rf"|^[\s*_(\[]*(blocked)[\s*_)\]]*:"
                            rf"|(?<![\s(*_\[-])[\s(*_\[-]+({CHAT_STATE_WORD})[\s*_)\].]*$"
                            rf"|(?<![^\W_])\(({CHAT_STATE_WORD}|blocked):[^()]*(?:\([^()]*\)[^()]*)*\)[\s*_.]*$", re.I)
CHAT_SKIP = re.compile(r"\bskipped\b:?\s*(.*)", re.I)


def chat_state(body):
    for mark, state in CHAT_MARKS.items():
        if body.startswith(mark):
            return state
    skip = CHAT_SKIP.search(body)
    if skip:
        return f"skipped: {skip.group(1).strip().strip('*_').strip()}"
    if body.startswith("⏭"):
        return f"skipped: {body.lstrip('⏭️ ').strip()}"
    edge = CHAT_EDGE_WORD.search(body)
    if edge:
        return CHAT_STATE_WORDS[next(word for word in edge.groups() if word).lower()]
    return None


def chat_worklist(text):
    items = []
    for line in text.splitlines():
        match = CHAT_ITEM.match(line)
        if match:
            body = (match.group(1) or match.group(2)).strip()
            items.append({"text": body, "state": chat_state(body)})
    marked = sum(1 for i in items if i["state"])
    if len(items) < 2 or marked < max(2, (len(items) + 1) // 2):
        return None
    return [{**i, "state": i["state"] or "pending"} for i in items]


LISTED_SKILL = re.compile(r"^- ([A-Za-z0-9_.:-]+)(?:: (.*?))?(?: \(file: [^)]*\))?$")


POLICY_HEADER = re.compile(r"^policy\s*:\s*(?P<inline>.*?)\s*(?:#.*)?$")
IMPLICIT_FALSE = re.compile(r"""\ballow_implicit_invocation\s*:\s*["']?false["']?\s*(?:[,}#]|$)""", re.IGNORECASE)


def disables_implicit_invocation(yaml_text: str) -> bool:
    in_policy = False
    for raw in yaml_text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if not raw[0].isspace():
            header = POLICY_HEADER.match(raw)
            in_policy = header is not None
            if header and header["inline"] and IMPLICIT_FALSE.search(header["inline"]):
                return True
        elif in_policy and IMPLICIT_FALSE.match(raw.strip()):
            return True
    return False


def gated_skills(skills):
    return sorted(path.parent.name for path in skills.glob("*/SKILL.md")
                  if (policy := path.parent / "agents/openai.yaml").is_file()
                  and disables_implicit_invocation(policy.read_text(encoding="utf-8")))


def listed_skills(text):
    """{name: description shown, or "" for a bare name} for each `- name` line of the skill listing a harness gives an agent."""
    return {m.group(1): m.group(2) or "" for m in map(LISTED_SKILL.match, text.splitlines()) if m}


# A delegate brief opens with the clauses `subagents.py clauses` prints, and a persona brief with the installed skill paths
# block `subagents.py brief` prints. Both are known from the generator's own output, not a copy of today's wording.
CLAUSE_BLOCK = re.compile(
    rf"- {re.escape(subagents.HARNESS_SKILL_READ_RULE)}\n"
    rf"(?:- [^\n]*\n)*?- {re.escape(subagents.CLAUSES_CLOSING)}(?:\n|$)"
)
SKILL_PATHS_OPENING = subagents.render_brief(subagents.load_roles(ROOT / "skills/poteto-mode")[0], ROOT / "skills").partition("\n\n")[0] + "\n\n"
BRIEF_HEAD = 300


def without_clauses(brief):
    if not isinstance(brief, str):
        return brief
    text = brief.lstrip()
    match = CLAUSE_BLOCK.match(text)
    return text[match.end():] if match else brief


def without_preamble(brief):
    """The brief after the clauses and the installed skill paths block at its top, in either order. Otherwise the brief."""
    remainder = without_clauses(brief)
    if remainder != brief:
        return without_preamble(remainder)
    text = brief.lstrip()
    if text.startswith(SKILL_PATHS_OPENING):
        return without_preamble(text[len(SKILL_PATHS_OPENING):].partition("\n\n")[2])
    return brief


def opening_line(brief):
    return without_preamble(brief).lstrip().partition("\n")[0].rstrip()


PERSONA_HEADINGS = {opening_line(subagents.render_brief(role, ROOT / "skills")): role.id
                    for role in subagents.load_roles(ROOT / "skills/poteto-mode")}


def briefed_persona(brief):
    return PERSONA_HEADINGS.get(opening_line(brief)) if isinstance(brief, str) else None


def wrapped_persona(brief):
    proven = briefed_persona(brief)
    if proven:
        return proven, None
    opening = without_clauses(brief)[:2000]
    named = next((p for p in ("poteto-agent", "comment-sicko") if p in opening), None)
    return named, "brief substring" if named else None


def brief_head(*parts):
    """What an adapter records as prompt_head: the start of the brief after its preamble, or of the brief as written when
    it is not text or holds nothing but the preamble. An empty head would read as a hidden brief."""
    if not all(isinstance(part, str) for part in parts):
        return parts[0][:BRIEF_HEAD]
    stripped = "\n".join(map(without_preamble, parts))
    return (stripped if stripped.strip() else "\n".join(parts))[:BRIEF_HEAD]


def timeout_for(case, harness):
    limits = case.get("timeout_s", 1800)
    if isinstance(limits, int):
        return limits
    return limits.get(harness, limits.get("default", 1800))


def execute(argv, cwd, env, timeout_s, stdout, stderr, stdin=None):
    started = time.monotonic()
    with create_file(stdout) as out, create_file(stderr) as err:
        proc = subprocess.Popen([str(a) for a in argv], cwd=cwd, env=env, stdout=out, stderr=err,
                                stdin=subprocess.DEVNULL if stdin is None else stdin, start_new_session=True)
        try:
            code, timed_out = proc.wait(timeout=timeout_s), False
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            code, timed_out = proc.wait(), True
    return {"argv": [str(a) for a in argv], "exit_code": code, "timed_out": timed_out,
            "duration_s": round(time.monotonic() - started, 1)}


def read_streams(turns):
    streams = {}
    for record in turns:
        if record.get("stream"):
            try:
                streams[record["stream"]] = read_file(Path(record["stream"]))
            except FileNotFoundError as error:
                raise GradeRefused("input_changed", f"turn stream vanished before harvest: {record['stream']}") from error
    return streams


def install_tree(ref, dest):
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", ref, "skills"],
                             check=True, capture_output=True).stdout
    with tempfile.TemporaryFile() as tmp:
        tmp.write(archive)
        tmp.seek(0)
        with tarfile.open(fileobj=tmp) as tar:
            for member in tar.getmembers():
                member.name = member.name.split("/", 1)[1] if "/" in member.name else ""
            tar.extractall(dest, members=[m for m in tar.getmembers() if m.name], filter="tar")


GIT_ISOLATION = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
GIT_IDENTITY = ["-c", "user.name=dev", "-c", "user.email=dev@example.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]


def apply_overlays(case, skills):
    """Rewrite installed skill text for an arm case. Each `old` must occur exactly once, so an arm never runs on text
    that moved under it. An overlay's `sha256` pins the whole file after that overlay, so the arm runs a branch's
    exact text."""
    for overlay in case.get("skill_overlays", []):
        rel = Path(overlay["file"])
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"{case['id']}: overlay path leaves the skill tree: {rel}")
        path = skills / rel
        text = path.read_text(encoding="utf-8")
        found = text.count(overlay["old"])
        if found != 1:
            raise ValueError(f"{case['id']}: overlay text occurs {found} times in {rel}, expected exactly once")
        text = text.replace(overlay["old"], overlay["new"])
        if "sha256" in overlay and hashlib.sha256(text.encode("utf-8")).hexdigest() != overlay["sha256"]:
            raise ValueError(f"{case['id']}: {rel} after its overlay does not match the pinned sha256")
        path.write_text(text, encoding="utf-8")


def seed_models_config(project, skills):
    """Copy the installed tree's shipped models file into the project's workspace config, so a run on the host HOME
    resolves the arm's defaults instead of the user's file. Returns the copy's project-relative path."""
    dest = project / ".agents" / MODELS_EXAMPLE.name
    dest.parent.mkdir(exist_ok=True)
    shutil.copyfile(skills / MODELS_EXAMPLE, dest)
    return dest.relative_to(project)


def git_run(dest, *args, **kwargs):
    return subprocess.run(["git", "-C", str(dest), *GIT_IDENTITY, *args], check=True,
                          env={**os.environ, **GIT_ISOLATION}, **kwargs)


def make_project(case, dest):
    shutil.copytree(FIXTURES / case["fixture"], dest, copy_function=shutil.copy)
    expect = case.get("expect", {})
    if harness := expect.get("delegate_harness"):
        arm = f"{expect['delegate_model']}@{expect['delegate_effort']}"
        config = dest / ".agents" / MODELS_EXAMPLE.name
        config.parent.mkdir(exist_ok=True)
        roles = ("feature", "refactoring", "bug-fix", "hardest-tasks")
        pins = "".join(f"{role}: {arm}\n" for role in roles)
        config.write_text(f"## {harness}\n{pins}default: inherit-parent\n", encoding="utf-8")
    git_run(dest, "init", "-q", "-b", "main")
    git_run(dest, "add", "-A")
    git_run(dest, "commit", "-qm", case.get("commit_message", "initial import"))
    for step in history_steps(case):
        if step.get("branch"):
            exists = subprocess.run(["git", "-C", str(dest), "rev-parse", "--verify", "--quiet", f"refs/heads/{step['branch']}"],
                                    capture_output=True).returncode == 0
            git_run(dest, "checkout", "-q", *([] if exists else ["-b"]), step["branch"])
        shutil.copytree(step["path"], dest, dirs_exist_ok=True, copy_function=shutil.copy)
        for rel in step.get("delete", []):
            (dest / rel).unlink()
        if step.get("commit", True):
            git_run(dest, "add", "-A")
            git_run(dest, "commit", "-q", "--allow-empty", "-F", "-", input=step["message"], text=True)


def baseline(project):
    """Every commit make_project wrote, root first and the checked-out head last, recorded before any turn so an agent's amend or rebase cannot move them."""
    head = git_run(project, "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()
    commits = git_run(project, "rev-list", "--reverse", "--topo-order", "--branches", capture_output=True, text=True).stdout.split()
    return [c for c in commits if c != head] + [head]


def history_steps(case):
    name = case.get("history")
    if not name:
        return []
    folder = HISTORIES / name
    spec = json.loads((folder / "steps.json").read_text(encoding="utf-8"))
    if spec.get("fixture") != case["fixture"]:
        raise ValueError(f"history {name} is for fixture {spec.get('fixture')}, case uses {case['fixture']}")
    return [{**step, "path": folder / step["dir"]} for step in spec["steps"]]


def split_entry(case, text, index):
    if index == 0 and case.get("entry"):
        return case["entry"], text
    match = ENTRY_PREFIX.match(text)
    if match and (ROOT / "skills" / match.group(1) / "SKILL.md").is_file():
        return match.group(1), match.group(2)
    return None, text


def fixture_lock(fixture):
    path = Path(tempfile.gettempdir()) / f"pstack-live-{fixture}.lock"
    handle = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "rb+")
    fcntl.flock(handle, fcntl.LOCK_EX)
    return handle


def drive(module, run, authorization):
    """Prepare the run and play its turns. Returns (login, detail, remedy) when a login died before or during a turn, else None."""
    try:
        module.prepare(run)
    except LoginRequired as expired:
        return expired.login, expired.detail, expired.remedy
    login = getattr(module, "LOGIN", None)
    lock = fixture_lock(run.case["fixture"]) if module.SHARES_HOST_TMP and run.case.get("tmp_lock", True) else None
    try:
        for i, text in enumerate(run.case["turns"]):
            record = module.turn(run, text, i)
            run.turns.append(record)
            _write_record(authorization, meta(run))
            dead = login and auth_death(login, record)
            if dead:
                return login, f"turn {i} exited {record['exit_code']} with {dead!r}", None
    finally:
        if lock:
            lock.close()
    return None


def discard_codex_downloads(snapshot):
    with closing(_Root.open(**snapshot)) as owned:
        owned.remove("codex-home/cache/remote_plugin_catalog")
        owned.remove("codex-home/plugins/cache/openai-curated-remote")


def run_case(harness, case_id, skills_at, out, index, hermes_retain_out=None, model=None, effort=None, workspace_models=False):
    if hermes_retain_out is not None and harness != "hermes":
        raise ValueError("--hermes-retain-out requires --harness hermes")
    if (model or effort) and harness not in RUN_OVERRIDES:
        raise ValueError(f"--model and --effort support {', '.join(RUN_OVERRIDES)}, not {harness}")
    case = load_case(case_id)
    if case.get("deferred") or case.get("kind", "live") != "live":
        raise SystemExit(f"{case_id} does not run live: kind {case.get('kind', 'live')}, deferred {case.get('deferred')}")
    target = case.get("expect", {}).get("delegate_harness")
    if target and (target != harness or workspace_models):
        raise ValueError(f"{case_id} requires --harness {target} and supplies its own models file. Omit --workspace-models.")
    module = adapter(harness)
    root = Path(tempfile.mkdtemp(prefix=f"{case['fixture']}-", dir=out)).resolve()
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", skills_at or case.get("skills_at", "HEAD")],
                            check=True, capture_output=True, text=True).stdout.strip()
    retention = Path(hermes_retain_out).absolute() if hermes_retain_out is not None else None
    if retention is not None:
        retention.mkdir(parents=True, exist_ok=True)
    run = Run(root, harness, case, commit, timeout_for(case, harness), hermes_retain_out=retention, model=model, effort=effort)
    run.project.parent.mkdir(parents=True)
    make_project(case, run.project)
    run.baseline = baseline(run.project)
    run.inputs = run_inputs(case)
    install_tree(run.skills_at, run.project / module.SKILLS_DIR)
    apply_overlays(case, run.project / module.SKILLS_DIR)
    run.implicit_off = gated_skills(run.project / module.SKILLS_DIR)
    if harness in ("codex", "claude-code"):
        from oracles import skill_texts
        run.skill_texts = skill_texts(run.project / module.SKILLS_DIR)
    private = [*module.PRIVATE_DIRS, *([seed_models_config(run.project, run.project / module.SKILLS_DIR)] if workspace_models else [])]
    exclude = run.project / ".git" / "info" / "exclude"
    exclude.write_text(exclude.read_text() + "".join(f"{d}\n" for d in private))
    scratch = [run.root / rel for rel in SCRATCH_ROOTS[harness]]
    for path in scratch:
        _Root.open(path, create=True).close()
    codex_root = _snapshot(root) if harness == "codex" else None
    authorization = _before_turns(run, scratch)
    pair = refusal = None
    try:
        died = drive(module, run, authorization)
        error = died and death_record(*died[:2])
        if os.path.lexists(run.project):
            project = _Root.open(run.project)
            try:
                project.remove(module.SKILLS_DIR / BOOTSTRAP_MODULES)
            finally:
                project.close()
        if run.turns or not died:
            trace = {**module.harvest(run), "x_implicit_off": run.implicit_off}
            if harness in ("codex", "claude-code"):
                trace["x_usage_limit"] = next(filter(None, map(usage_limit, run.turns)), None)
            _seal(authorization, meta(run), trace, error=error)
            if codex_root is not None and not died:
                discard_codex_downloads(codex_root)
            try:
                verdict = grade(authorization)
            except GradeRefused as refused:
                refusal = refused.receipt
        else:
            verdict = error_verdict(case, harness, commit, error)
            write_file(root / "verdict.json", _json(verdict))
    except BaseException as original:
        owner = getattr(run, "_hermes_evidence", None)
        if owner is not None and retention is not None:
            from harnesses.hermes_evidence import OwnedExport
            try:
                pair = owner.retain_pair(OwnedExport(retention / ("pair-" + owner.binding.run_id)))
                original.add_note(f"Hermes exception evidence retained at {pair.root}")
            except Exception as export_error:
                original.add_note(str(export_error))
        if owner is not None:
            owner.close()
        raise
    else:
        owner = getattr(run, "_hermes_evidence", None)
        try:
            if owner is not None and retention is not None:
                from harnesses.hermes_evidence import OwnedExport
                pair = owner.retain_pair(OwnedExport(retention / ("pair-" + owner.binding.run_id)))
        finally:
            if owner is not None:
                owner.close()
    screen = {"run": str(root), "authorization_id": authorization._id, "case": case_id, "harness": harness, "n": index,
              **({"hermes_pair": str(pair.root)} if pair is not None else {}),
              **({"refusal": refusal} if refusal else {"verdicts": {p: v["verdict"] for p, v in verdict["promises"].items()}})}
    print(json.dumps(screen))
    if died:
        raise LoginRequired(*died)
    return screen


def meta(run):
    return run_record(run, run.turns)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--harness", required=True, choices=sorted(HARNESSES))
    r.add_argument("--case", required=True, action="append")
    r.add_argument("--runs", type=int, default=1)
    r.add_argument("--skills-at", help="skills commit; default the case's skills_at pin, else HEAD")
    r.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "pstack-live"))
    r.add_argument("--hermes-retain-out", help="durable parent for private Hermes evidence and paired exports")
    r.add_argument("--model", help="model for every turn of every case in this invocation (claude-code, codex)")
    r.add_argument("--effort", help="reasoning effort for every turn of every case in this invocation (claude-code, codex)")
    r.add_argument("--workspace-models", action="store_true",
                   help="copy the installed anyharness/examples/anyharness-models.md to the project's .agents/, which outranks the user's file")
    g = sub.add_parser("grade")
    g.add_argument("run_ids", nargs="+", help="controller-issued run IDs")
    g.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "pstack-live"))
    p = sub.add_parser("report")
    p.add_argument("out")
    p.add_argument("--upstream")
    p.add_argument("--upstream-ref")
    args = parser.parse_args(argv)
    if args.cmd == "run":
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        refused = False
        try:
            preflight(args.harness)
            for case_id in args.case:
                for n in range(args.runs):
                    screen = run_case(args.harness, case_id, args.skills_at, out, n, args.hermes_retain_out, args.model, args.effort,
                                      workspace_models=args.workspace_models)
                    if "refusal" in screen:
                        refused = True
                        if screen["refusal"]["reason"] in BATCH_REFUSALS:
                            print(f"batch stopped: {screen['refusal']['reason']}: {screen['refusal']['detail']}", file=sys.stderr)
                            return 2
        except LoginRequired as expired:
            print(f"wave stopped: {expired}", file=sys.stderr)
            return 3
        return 2 if refused else 0
    if args.cmd == "grade":
        for run_id in args.run_ids:
            try:
                print(json.dumps(grade(_lookup(args.out, run_id))))
            except GradeRefused as refusal:
                print(json.dumps({"refusal": refusal.receipt}), file=sys.stderr)
                return 2
        return 0
    import ledger
    import report
    with ledger.upstream_tree(args.upstream, args.upstream_ref) as upstream:
        print(report.render(Path(args.out), upstream))
    return 0


if __name__ == "__main__":
    sys.exit(main())
