import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import urllib.parse
import uuid
from pathlib import Path
from typing import NamedTuple

import live
import plan_receipts
from oracles import shell_output_fields
from grade_boundary import GradeRefused, copy_file
from harnesses.login import Login, LoginRequired

SKILLS_DIR = ".agents/skills"
PRIVATE_DIRS = [".agents/"]
SHARES_HOST_TMP = True

DEFAULT_BIN = Path.home() / ".grok" / "bin" / "grok"
EFFORT = "high"
ENV_KEPT = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "TERM", "USER", "LOGNAME", "SHELL", "TZ",
            "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
            "http_proxy", "https_proxy", "no_proxy")
HOME_DIRS = (".config", ".local", ".cache", ".npm")
GITCONFIG = """[user]
\tname = dev
\temail = dev@example.com
[commit]
\tgpgsign = false
[init]
\tdefaultBranch = main
"""
LOCAL_COMMANDS = ("/compact",)
SESSION_FILES = ("chat_history.jsonl", "events.jsonl", "usage.json", "summary.json", "tool_definitions.json")

AUTH_PROVIDER = """#!{python}
import datetime, json, sys
entry = next(v for v in json.load(open({auth!r})).values() if isinstance(v, dict) and v.get("key"))
expires = datetime.datetime.fromisoformat(entry["expires_at"].replace("Z", "+00:00"))
ttl = int((expires - datetime.datetime.now(datetime.timezone.utc)).total_seconds())
if ttl < 300:
    sys.exit("host grok token expires in under 5 minutes; run `GROK_AUTH_EARLY_INVALIDATION_SECS=300 grok models` on the host to refresh it")
print(json.dumps({{"access_token": entry["key"], "expires_in": ttl}}))
"""

CONFIG = """[cli]
auto_update = false

[models]
default_reasoning_effort = "{effort}"

[auth]
auth_provider_command = "{provider}"

[skills]
ignore = [{ignored}]

[compat.claude]
skills = false
agents = false
hooks = false
mcps = false
rules = false

[compat.cursor]
skills = false
agents = false
hooks = false
mcps = false
rules = false

[compat.codex]
skills = false
hooks = false

[marketplace]
default_skills_installs_purged = true
official_marketplace_auto_installed = true
"""

READ_COMMANDS = {"cat", "head", "tail", "sed", "less", "more", "nl", "bat", "awk"}
TODO_STATES = {"pending": "pending", "in_progress": "in progress", "completed": "completed",
               "cancelled": "skipped: cancelled"}
PERSONA_LINE = re.compile(r"^persona: ([\w-]+)[ \t]*$", re.M)
USER_QUERY = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
SKILL_REF = re.compile(r'<skill name="([^"]+)"')


def host_home():
    return Path.home()


def host_grok_home():
    return Path(os.environ.get("GROK_HOME") or host_home() / ".grok")


def home(run):
    return run.root / "home"


def grok_home(run):
    return run.root / "grok-home"


def child_env(run):
    env = {k: os.environ[k] for k in ENV_KEPT if k in os.environ}
    env.update(HOME=str(home(run)), GROK_HOME=str(grok_home(run)), GROK_FOLDER_TRUST="0",
               TMPDIR=str(run.root / "tmp"), **plan_receipts.env(run.root))
    return env


def resolve_binary(env):
    candidates = [("GROK_BIN", os.environ.get("GROK_BIN")), ("PATH", shutil.which("grok", path=env.get("PATH"))),
                  ("default", str(DEFAULT_BIN))]
    rejected = []
    for source, path in candidates:
        if not path:
            continue
        try:
            if not Path(path).exists():
                continue
            probe = subprocess.run([path, "--version"], env=env, capture_output=True, text=True, errors="replace",
                                   timeout=60)
        except (OSError, subprocess.TimeoutExpired) as error:
            rejected.append({"source": source, "path": path, "error": repr(error)})
            continue
        if probe.returncode == 0:
            return {"source": source, "path": path, "version": probe.stdout.strip(), "rejected": rejected}
        rejected.append({"source": source, "path": path, "exit_code": probe.returncode, "stderr": probe.stderr[-300:]})
    raise RuntimeError(f"no working grok binary; rejected: {json.dumps(rejected)}")


def host_token_expiry(auth):
    data = json.loads(auth.read_text())
    entry = next((v for v in data.values() if isinstance(v, dict) and v.get("expires_at")), None)
    return datetime.datetime.fromisoformat(entry["expires_at"].replace("Z", "+00:00")) if entry else None


LOGIN = Login("grok", "grok login", re.compile(
    r"Run `grok login`|auth token is invalid or expired|Not authenticated|Authentication required|no xAI credential|"
    r"Invalid or expired credentials|sign-in helper could not renew", re.I))
TOKEN_MARGIN = datetime.timedelta(minutes=5)
RENEWAL_TIMEOUT_S = 120
EXCERPT_HEAD = 100
EXCERPT_TAIL = 200
NOT_RUN_REMEDY = "Get `grok models` to run on the host, then start the wave again"


class Renewal(NamedTuple):
    cause: str
    ran: bool


def expiring(auth):
    expiry = host_token_expiry(auth)
    return expiry is not None and expiry <= datetime.datetime.now(datetime.timezone.utc) + TOKEN_MARGIN


def excerpt(output):
    """One line of grok's output. Grok prints the cause of an exit 0 first and the error of a failure last, so keep both ends."""
    text = " ".join(output.split())
    return text if len(text) <= EXCERPT_HEAD + EXCERPT_TAIL else f"{text[:EXCERPT_HEAD]} ... {text[-EXCERPT_TAIL:]}"


def renew(env):
    try:
        argv = [resolve_binary(env)["path"], "models"]
    except RuntimeError as error:
        return Renewal(f"`grok models` never ran: {error}", False)
    command = " ".join(argv)
    try:
        done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=RENEWAL_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as error:
        return Renewal(f"`{command}` did not finish: {error!r}", False)
    output = excerpt(done.stdout + done.stderr)
    return Renewal(f"`{command}` exited {done.returncode}" + (f": {output}" if output else ""), True)


def preflight():
    auth = host_grok_home() / "auth.json"
    if not auth.is_file():
        raise LoginRequired(LOGIN, f"no login at {auth}")
    if not expiring(auth):
        return
    # grok renews a token only when it counts the token as expired, so match its early expiry to TOKEN_MARGIN.
    # grok debug logs can carry token prefixes, and the refusal forwards an excerpt of the renewal's output.
    env = {**os.environ, "GROK_HOME": str(host_grok_home()),
           "GROK_AUTH_EARLY_INVALIDATION_SECS": str(int(TOKEN_MARGIN.total_seconds())), "RUST_LOG": "off"}
    env.pop("GROK_LOG_FILE", None)
    cause, ran = renew(env)
    remedy = None if ran else NOT_RUN_REMEDY
    if not auth.is_file():
        raise LoginRequired(LOGIN, f"grok removed the host login at {auth} during renewal, and {cause}", remedy)
    if expiring(auth):
        expiry = host_token_expiry(auth)
        verb = "expired" if expiry <= datetime.datetime.now(datetime.timezone.utc) else "expires"
        raise LoginRequired(LOGIN, f"the host token {verb} at {expiry:%Y-%m-%dT%H:%MZ}, and {cause}", remedy)


def prepare(run):
    root = run.root
    for name in ("home", "grok-home", "tmp", "transcripts"):
        (root / name).mkdir(exist_ok=True)
    plan_receipts.prepare(root, run.project / SKILLS_DIR)
    for name in HOME_DIRS:
        (home(run) / name).mkdir(exist_ok=True)
    (home(run) / ".gitconfig").write_text(GITCONFIG)
    preflight()
    auth = host_grok_home() / "auth.json"
    provider = root / "auth-provider.py"
    provider.write_text(AUTH_PROVIDER.format(python=shutil.which("python3") or "/usr/bin/python3", auth=str(auth)))
    provider.chmod(0o755)
    ignored = ", ".join(json.dumps(str(host_home() / d)) for d in
                        (".agents/skills", ".claude/skills", ".grok/skills", ".cursor/skills", ".codex/skills"))
    (grok_home(run) / "config.toml").write_text(CONFIG.format(effort=EFFORT, provider=provider, ignored=ignored))

    env = child_env(run)
    launch = resolve_binary(env)
    login = subprocess.run([launch["path"], "login"], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=120)
    (root / "login.log").write_text(login.stdout + login.stderr)
    if login.returncode != 0:
        raise LoginRequired(LOGIN, f"`grok login` failed under the run's own home: {(login.stdout + login.stderr)[-300:]}")
    inspected = subprocess.run([launch["path"], "inspect", "--json"], cwd=run.project, env=env,
                               capture_output=True, text=True, timeout=120, check=True)
    (root / "inspect.json").write_text(inspected.stdout)
    inspect = json.loads(inspected.stdout)
    launch["cli_version"] = inspect.get("grokVersion")
    outside = sorted({s["source"].get("path", "") for s in inspect.get("skills", [])
                      if s["source"].get("type") not in ("builtin", "bundled")
                      and not s["source"].get("path", "").startswith(str(run.project / SKILLS_DIR))})
    launch["host_skills"] = outside
    (root / "launch.json").write_text(json.dumps(launch, indent=1) + "\n")
    if outside:
        raise RuntimeError(f"grok discovers skills outside the run's skills tree: {outside[:5]}")


def session_files(run):
    return sorted((grok_home(run) / "sessions").glob("*/*/chat_history.jsonl"))


def turn(run, text, index):
    launch = json.loads((run.root / "launch.json").read_text())
    skill, rest = live.split_entry(run.case, text, index)
    prompt = f"/{skill} {rest}".rstrip() if skill else text
    transcripts = run.root / "transcripts"
    stream, errors = (transcripts / f"turn-{index}.{ext}" for ext in ("json", "err"))
    if index:
        session = next((t["session_id"] for t in reversed(run.turns) if t.get("session_id")), None)
        if not session:
            raise RuntimeError("no session id from an earlier turn to resume")
        session_args = ["--resume", session]
    else:
        session = str(uuid.uuid4())
        session_args = ["--session-id", session]
    tools = [] if run.case.get("env", {}).get("todo_tools") is not False else ["--disallowed-tools", "todo_write"]
    argv = [launch["path"], "-p", prompt, "--cwd", run.project, "--always-approve", "--effort", EFFORT,
            "--output-format", "json", *tools, *session_args]
    record = live.execute(argv, run.project, child_env(run), run.timeout_s, stream, errors)
    record.update(index=index, session_id=session, stream=str(stream), stderr=str(errors),
                  grok_bin=launch["path"], grok_bin_source=launch["source"])
    return record


def load_jsonl(data):
    rows = []
    for line in data.decode(errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


def shell_reads(command, cwd):
    paths, segments = [], []
    for line in command.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            continue
        current = []
        for tok in tokens:
            if tok and set(tok) <= set(";&|"):
                segments.append(current)
                current = []
            else:
                current.append(tok)
        segments.append(current)
    for seg in segments:
        while seg and ("=" in seg[0] and not seg[0].startswith("-")):
            seg = seg[1:]
        if not seg or os.path.basename(seg[0]) not in READ_COMMANDS:
            continue
        name = os.path.basename(seg[0])
        args = seg[1:]
        skip_script = name in ("sed", "awk") and not any(a in ("-e", "-f") for a in args)
        after_redirect = False
        for arg in args:
            if after_redirect:
                after_redirect = False
                continue
            if arg in (">", ">>", "<", "2>", "&>"):
                after_redirect = arg != "<"
                continue
            if arg.startswith("-"):
                continue
            if skip_script:
                skip_script = False
                continue
            if re.fullmatch(r"\d+", arg):
                continue
            full = arg if os.path.isabs(arg) else os.path.normpath(os.path.join(cwd or "", arg))
            if os.path.isfile(full):
                paths.append(full)
    return paths


def turn_prompts(run):
    prompts = []
    for record in run.turns:
        argv = record.get("argv") or []
        prompts.append(argv[argv.index("-p") + 1] if "-p" in argv else "")
    return prompts


def turn_of_index(prompt_index, prompts):
    """Grok counts only the prompts it sends to the model, so a `/compact` turn takes no prompt_index."""
    sent = [index for index, prompt in enumerate(prompts) if prompt.strip() not in LOCAL_COMMANDS]
    return sent[prompt_index] if prompt_index < len(sent) else prompt_index


def turn_of_prompt(prompt, prompts, previous):
    matches = [index for index, known in enumerate(prompts) if known.strip() == prompt.strip() and index > previous]
    return matches[0] if matches else previous + 1


def turns_without_events(events, turn_count):
    return [turn for turn in range(turn_count) if not any(e.get("turn") == turn for e in events)]


def text_worklist(text):
    return live.chat_worklist(text)

def todo_merges(args):
    """Grok's `todo_write` schema defaults `merge` to true, so only an explicit false replaces the list."""
    return str(args.get("merge", True)).lower() not in ("false", "0")


def todo_snapshot(args, previous):
    merged = {todo.get("id") or object(): dict(todo) for todo in previous} if todo_merges(args) else {}
    for todo in args.get("todos") or []:
        key = todo.get("id") or object()
        if key in merged:
            merged[key].update({k: v for k, v in todo.items() if v is not None})
        else:
            merged[key] = dict(todo)
    return list(merged.values())


TODO_LINE = re.compile(r"- \[([a-z_]+)\] (\S+?): ")


def todo_result(content, called):
    """The whole list a `todo_write` result prints as `- [status] id: text` lines, or None.

    None when any line is not such a line or the call names an id the list lacks: Grok accepts any string id, so a line the pattern cannot split proves nothing about the list.
    """
    lines = (content or "").rstrip("\n").split("\n")
    listed = [TODO_LINE.match(line) for line in lines]
    if not all(listed) or not set(called) <= {m.group(2) for m in listed}:
        return None
    return [{"id": m.group(2), "content": line[m.end():], "status": m.group(1)} for m, line in zip(listed, lines)]


def called_ids(args):
    return [str(todo["id"]) for todo in (args or {}).get("todos") or [] if todo.get("id") is not None]


def todo_items(todos):
    return [{**({"id": str(t["id"])} if t.get("id") else {}), "text": t.get("content", ""),
             "state": TODO_STATES.get(t.get("status"), t.get("status") or "pending")} for t in todos]


def parse_session(chat, cwd, entry_skill, lead=False, prompts=(), matcher=None):
    events, files, worklist, spawns, names, inputs = [], [], [], [], {}, {}
    model = effort = final = first_reply = None
    turn, turn_skills = 0, []
    injected = False
    read_entry = False
    todos, snapshots = [], {}
    compactions, rewriting = [], None
    injection = re.compile(rf'<skill name="{re.escape(entry_skill)}"[^>]*args=') if entry_skill else None

    def mark():
        return {"turn": turn} if lead else {}

    def add(event):
        event["seq"] = len(events)
        event.update(mark())
        events.append(event)
        return event["seq"]

    for rec in load_jsonl(chat):
        kind = rec.get("type")
        if kind == "user" and rec.get("synthetic_reason") == "compaction_meta":
            if not rewriting:
                rewriting = {"source": "chat_history"}
                compactions.append(rewriting)
            rewriting["turn"] = turn
        if kind == "user" and not rec.get("synthetic_reason") and lead and (
                "prompt_index" in rec or USER_QUERY.search(text_of(rec.get("content")))):
            body = text_of(rec.get("content"))
            query = USER_QUERY.search(body)
            prompt = query.group(1) if query else body
            turn = turn_of_index(rec["prompt_index"], prompts) if "prompt_index" in rec else turn_of_prompt(prompt, prompts, turn if events else -1)
            add({"kind": "user", "text": prompt})
            turn_skills += [{"turn": turn, "skill": name} for name in SKILL_REF.findall(body)]
        if kind == "user" and not rec.get("synthetic_reason") and injection and injection.search(text_of(rec.get("content"))):
            injected = True
        elif kind == "assistant":
            rewriting = None
            model = rec.get("model_id") or model
            effort = rec.get("reasoning_effort") or effort
            content = text_of(rec.get("content"))
            if content.strip():
                seq = add({"kind": "text", "text": content})
                final = content
                first_reply = first_reply or content
                items = text_worklist(content)
                if items:
                    worklist.append({"seq": seq, **mark(), "carrier": "text", "items": items})
            for call in rec.get("tool_calls") or []:
                try:
                    args = json.loads(call.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {"_raw": call.get("arguments")}
                name = call.get("name")
                names[call.get("id")], inputs[call.get("id")] = name, args
                seq = add({"kind": "tool_call", "name": name, "input": args, "id": call.get("id")})
                reads = []
                if name == "read_file" and args.get("target_file"):
                    path = args["target_file"]
                    reads = [path if os.path.isabs(path) else os.path.normpath(os.path.join(cwd, path))]
                elif name == "run_terminal_command":
                    reads = shell_reads(args.get("command", ""), cwd)
                elif name == "todo_write":
                    todos = todo_snapshot(args, todos)
                    snapshots[call.get("id")] = {"seq": seq, **mark(), "carrier": name, "items": todo_items(todos)}
                    worklist.append(snapshots[call.get("id")])
                elif name == "spawn_subagent":
                    desc = args.get("description") or ""
                    tag = re.match(r"\s*\[([^\]]+)\]", desc)
                    agent_type = args.get("subagent_type") if isinstance(args.get("subagent_type"), str) else None
                    persona = tag.group(1) if tag else None
                    persona_source = "description tag" if persona and persona not in live.PERSONA_HEADINGS.values() else None
                    if not persona and agent_type is not None:
                        if agent_type.startswith("pstack-effort-"):
                            persona, persona_source = live.wrapped_persona(args.get("prompt") or "")
                        else:
                            persona = agent_type
                    elif not persona:
                        persona = live.briefed_persona(args.get("prompt") or "")
                    spawns.append({"seq": seq, **mark(), "tool": name, "persona": persona,
                                   **({"x_persona_source": persona_source} if persona_source else {}),
                                   "subagent_type": agent_type,
                                   "model": args.get("model"), "effort": args.get("reasoning_effort"),
                                   "prompt_head": live.brief_head(args.get("prompt") or ""),
                                   "x_description": desc,
                                   "x_background": args.get("background"), "x_resume_from": args.get("resume_from")})
                files.extend(reads)
                if entry_skill and any(p.endswith(f"{entry_skill}/SKILL.md") for p in reads):
                    read_entry = True
        elif kind == "tool_result":
            content = text_of(rec.get("content"))
            ok = not re.match(r"\s*(error|Error:|failed|Tool execution failed)", content or "")
            name = names.get(rec.get("tool_call_id"))
            listed = todo_result(content, called_ids(inputs.get(rec["tool_call_id"]))) if name == "todo_write" and rec.get("tool_call_id") in snapshots else None
            if listed:
                todos = listed
                snapshots[rec["tool_call_id"]]["items"] = todo_items(todos)
            add({"kind": "tool_result", "name": name, "ok": ok, "output_head": (content or "")[:400],
                 **shell_output_fields(name, inputs.get(rec.get("tool_call_id")), content or ""),
                 **(matcher.fields(content or "", name) if matcher else {}), "id": rec.get("tool_call_id")})
    return {"events": events, "files_read": list(dict.fromkeys(files)), "worklist": worklist, "spawns": spawns,
            "final_reply": final, "model": model, "effort": effort, "injected": injected, "read_entry": read_entry,
            "first_reply": first_reply, "turn_skills": turn_skills, "compactions": compactions}


def decoded_cwd(chat_path):
    return urllib.parse.unquote(chat_path.parent.parent.name)


def copy_session(session_dir, destination):
    target = destination / session_dir.parent.name / session_dir.name
    sources = [session_dir / name for name in SESSION_FILES if (session_dir / name).exists(follow_symlinks=False)]
    copied = {}
    for source in [*sources, *sorted(session_dir.glob("subagents/*/meta.json"))]:
        out = target / source.relative_to(session_dir)
        try:
            copied[out] = copy_file(source, out)
        except FileNotFoundError as error:
            raise GradeRefused("input_changed", f"session file vanished before its copy: {source}") from error
    return copied


def entry_state(run, lead):
    skill = run.case.get("entry")
    if not skill:
        return "not-observed"
    if not (run.project / SKILLS_DIR / skill / "SKILL.md").is_file():
        return "not-registered"
    if lead["injected"]:
        return "injected"
    return "read" if lead["read_entry"] else "not-observed"


def turn_entries(run, lead):
    found = []
    for index, text in enumerate(run.case["turns"][:len(run.turns)]):
        skill = live.split_entry(run.case, text, index)[0]
        if not skill:
            continue
        if not (run.project / SKILLS_DIR / skill / "SKILL.md").is_file():
            state = "not-registered"
        elif {"turn": index, "skill": skill} in lead["turn_skills"]:
            state = "injected"
        else:
            state = "not-observed"
        found.append({"turn": index, "skill": skill, "entry": state})
    return found


def host_skill_hits(contents):
    roots = [str(host_home() / d) for d in (".claude/skills", ".agents/skills", ".grok/skills", ".cursor/skills", ".codex/skills")]
    return sorted({root for data in contents for root in roots if root in data.decode(errors="replace")})


def harvest(run):
    chats = session_files(run)
    lead_ids = list(dict.fromkeys(t["session_id"] for t in run.turns if t.get("session_id")))
    leads = [c for c in chats if c.parent.name in lead_ids]
    children = [c for c in chats if c not in leads]
    transcripts = run.root / "transcripts" / "sessions"
    evidence = {path: data for c in [*leads, *children] for path, data in copy_session(c.parent, transcripts).items()}
    leads, children = ([transcripts / c.parent.parent.name / c.parent.name / c.name for c in group] for group in (leads, children))
    missing = next((chat for chat in [*leads, *children] if chat not in evidence), None)
    if missing:
        raise GradeRefused("input_changed", f"session chat vanished before its copy: {missing}")
    entry = run.case.get("entry")
    cwd = str(run.project)
    empty = {"events": [], "files_read": [], "worklist": [], "spawns": [], "final_reply": None,
             "model": None, "effort": None, "injected": False, "read_entry": False,
             "first_reply": None, "turn_skills": [], "compactions": []}
    receipts = plan_receipts.collect_run(run.root)
    lead = parse_session(evidence[leads[0]], decoded_cwd(leads[0]), entry, lead=True, prompts=turn_prompts(run),
                         matcher=plan_receipts.matcher(receipts)) if leads else empty
    launch = json.loads((run.root / "launch.json").read_text()) if (run.root / "launch.json").is_file() else {}

    metas = {}
    for lead_chat in leads:
        for meta_path in sorted(p for p in evidence if p.name == "meta.json" and p.parents[2] == lead_chat.parent):
            metas[meta_path] = json.loads(evidence[meta_path])
    subagents, matched, first_replies = [], set(), {}
    for chat in children:
        child = parse_session(evidence[chat], decoded_cwd(chat), entry)
        first_replies[chat.parent.name] = child["first_reply"]
        meta = next((m for m in metas.values() if m.get("child_session_id") == chat.parent.name), {})
        matched.add(chat.parent.name)
        subagents.append({
            "session_id": chat.parent.name, "parent_session_id": meta.get("parent_session_id"),
            "cwd": decoded_cwd(chat), "worktree": "/worktrees/" in decoded_cwd(chat),
            "subagent_type": meta.get("subagent_type"), "description": meta.get("description"),
            "model": child["model"] or meta.get("effective_model_id"), "effort": child["effort"],
            "files_read": child["files_read"], "worklist": child["worklist"], "spawns": child["spawns"],
            "event_count": len(child["events"]), "final_reply": child["final_reply"], "chat": str(chat)})
    by_description = list(metas.values())
    for spawn in lead["spawns"]:
        call_prompt = lead["events"][spawn["seq"]]["input"].get("prompt") or ""
        for i, meta in enumerate(by_description):
            meta_prompt = meta.get("prompt") or ""
            if (meta.get("description") == spawn["x_description"]
                    and meta_prompt[:live.BRIEF_HEAD] == call_prompt[:live.BRIEF_HEAD]
                    and live.brief_head(meta_prompt) == spawn["prompt_head"]):
                spawn["model"] = spawn["model"] or meta.get("effective_model_id")
                spawn["x_child_session_id"] = meta.get("child_session_id")
                by_description.pop(i)
                break
    for spawn in lead["spawns"]:
        reply = first_replies.get(spawn.get("x_child_session_id"))
        line = PERSONA_LINE.search(reply or "")
        spawn["x_child_first_reply"] = reply[:200] if reply else None
        spawn["x_persona_line"] = line.group(1) if line else None
    for spawn in lead["spawns"]:
        for key in ("x_description", "x_background", "x_resume_from"):
            spawn.pop(key, None)

    last = run.turns[-1] if run.turns else {}
    streams = live.read_streams(run.turns)
    return {
        "harness": "grok",
        "cli_version": launch.get("cli_version") or launch.get("version"),
        "model": lead["model"],
        "effort": lead["effort"] or EFFORT,
        "argv": run.turns[0]["argv"] if run.turns else [],
        "cwd": cwd,
        "exit_code": last.get("exit_code"),
        "duration_s": round(sum(t.get("duration_s", 0) for t in run.turns), 1),
        "entry": entry_state(run, lead),
        "events": lead["events"],
        "files_read": lead["files_read"],
        "worklist": lead["worklist"],
        "spawns": lead["spawns"],
        "final_reply": lead["final_reply"],
        "transcript_paths": [*map(str, evidence), *streams],
        "x_binary": {k: launch.get(k) for k in ("path", "source", "version", "rejected")},
        "x_turns": [{k: t.get(k) for k in ("index", "session_id", "argv", "exit_code", "timed_out", "duration_s")}
                    for t in run.turns],
        "x_session_ids": lead_ids,
        "x_todo_tools": "off" if run.case.get("env", {}).get("todo_tools") is False else "on",
        "x_turn_entries": turn_entries(run, lead),
        "x_turns_without_events": turns_without_events(lead["events"], len(run.turns)),
        "x_compactions": lead["compactions"],
        "x_subagents": subagents,
        "x_unlinked_children": sorted(s["session_id"] for s in subagents if not s["parent_session_id"]),
        "x_host_skill_hits": host_skill_hits([*evidence.values(), *streams.values()]),
        "x_cost_usd_lead": lead_cost(leads, evidence),
        "x_timed_out": any(t.get("timed_out") for t in run.turns),
        **plan_receipts.trace_fields(receipts),
    }


def lead_cost(leads, evidence):
    ticks = 0
    for chat in leads:
        usage = chat.parent / "usage.json"
        if usage in evidence:
            try:
                ticks += json.loads(evidence[usage]).get("session", {}).get("costUsdTicks", 0) or 0
            except (json.JSONDecodeError, AttributeError):
                pass
    return round(ticks / 1e10, 4)
