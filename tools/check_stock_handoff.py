#!/usr/bin/env python3
"""Disprove an unsafe stock-to-managed handoff using the actual pinned engines."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "skills/poteto-mode/scripts/no-mistakes.py"
SOURCE_BUILD = ROOT / "tools/source_build.py"
IMAGE = "python:3.12-bookworm"
FIXTURE = Path("/fixture")
SKIP = "intent,rebase,review,test,document,lint,push,pr,ci"
PUBLICATION_STEPS = {"review", "push", "pr"}


def command(cwd, env, *args, expected=0, timeout=90):
    args = [str(arg) for arg in args]
    print(f"\n{cwd} $ {' '.join(args)}", flush=True)
    result = subprocess.run(args, cwd=cwd, env=env, text=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    print(result.stdout, end="", flush=True)
    print(f"exit={result.returncode}", flush=True)
    if result.returncode != expected:
        raise RuntimeError(f"Expected exit {expected}, got {result.returncode}: {args}")
    return result.stdout


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def build_inputs(archive, work, bundle):
    wrapper = runpy.run_path(str(WRAPPER))
    retained = work / "upstream.tar.gz"
    shutil.copyfile(archive, retained)
    source = wrapper["unpack"](retained, work)
    print(f"Stock archive SHA-256 {wrapper['SHA256']}, revision {wrapper['REV']}", flush=True)
    go = shutil.which("go")
    if not go:
        raise RuntimeError("Go 1.25.0 is required")
    home = work / "home"
    home.mkdir()
    env = dict(HOME=str(home), PATH=f"{Path(go).parent}:/usr/bin:/bin",
               GOENV="off", GOTOOLCHAIN="local", GOWORK="off", CGO_ENABLED="0",
               GOCACHE=str(work / "go-cache"), GOMODCACHE=str(work / "go-mod"),
               GOOS="linux", GOARCH="amd64", GOPROXY="https://proxy.golang.org",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    version = command(source, env, go, "version")
    require("go1.25.0 " in version, "Expected Go 1.25.0")
    command(source, env, go, "build", "-mod=readonly", "-trimpath",
            "-o", bundle / "stock", "./cmd/no-mistakes", timeout=600)
    patch = wrapper["download"](work, "patch")
    wrapper["verified"](patch.read_bytes(), wrapper["CONTRACT"]["patch"])
    command(source, env, "git", "apply", "--no-index", "--unidiff-zero", patch)
    build = wrapper["CONTRACT"]["targets"]["linux-amd64"]["source_key"]
    command(source, env, go, "build", "-mod=readonly", "-trimpath", "-ldflags",
            f"-X github.com/kunchenguid/no-mistakes/internal/ipc.PstackBuild={build}",
            "-o", bundle / "managed", "./cmd/no-mistakes", timeout=600)
    shutil.copyfile(source / "LICENSE", bundle / "LICENSE")
    shutil.copyfile(WRAPPER, bundle / WRAPPER.name)
    scripts = bundle / WRAPPER.stem
    scripts.mkdir()
    for name in ("managed.py", "gatekeeper.json"):
        shutil.copyfile(WRAPPER.with_suffix("") / name, scripts / name)
    shutil.copyfile(__file__, bundle / "probe.py")
    shutil.copyfile(SOURCE_BUILD, bundle / SOURCE_BUILD.name)
    for name in ("stock", "managed"):
        with (bundle / name).open("rb") as stream:
            print(f"{name} SHA-256 {hashlib.file_digest(stream, 'sha256').hexdigest()}", flush=True)


def inventory(text, repository_id, branch, head, prior=None, *, publish=False):
    record = re.fullmatch(
        r'schema: branch-publication\.v1\nscope:\n'
        r'  repository_id: (.+)\n  branch: (.+)\ninventory_complete: true\n'
        r'creation_order: "created_at DESC, id DESC"\nnewest_run_id: "([A-Z0-9]+)"\nrun:\n'
        r'((?:  [a-z_]+: .+\n)+)'
        r'  steps\[(\d+)\]\{position,step,recorded,status\}:\n((?:    .+\n)*)'
        r'runs\[(\d+)\]\{id,created_at,status,current_step\}:\n'
        r'((?:  "[A-Z0-9]+",\d+,[a-z_]+,[a-z_]+\n)+)other_running_run_ids\[0\]:\n?', text)
    if not record:
        raise RuntimeError("Expected one complete stock branch inventory")
    repo, name, newest, selected, step_count, steps, count, history = record.groups()
    fields = {}
    for line in selected.splitlines():
        key, value = line[2:].split(": ", 1)
        require(key not in fields, f"Duplicate selected run field: {key}")
        fields[key] = value
    require(repo in (repository_id, json.dumps(repository_id)) and name == branch and
            fields.get("repository_id") == repo and fields.get("branch") == branch and
            fields.get("id") == json.dumps(newest) and fields.get("head_sha") in (head, json.dumps(head)),
            "Stock run does not match the submitted repository, branch, ID and head")
    state = fields.get("status")
    require(state in ("pending", "running", "completed", "failed"), "Unexpected stock run status")
    rows = {}
    for line in history.splitlines():
        quoted_id, _, status, _ = line.split(",")
        run_id = json.loads(quoted_id)
        require(run_id not in rows, "Duplicate stock history row")
        rows[run_id] = status
    require(len(rows) == int(count) and next(iter(rows)) == newest and rows[newest] == state,
            "Stock history disagrees with the selected run")
    if prior is not None:
        require(prior != newest and rows.get(prior) == "completed", "Stock history was lost")
    elif state == "completed":
        executed = PUBLICATION_STEPS if publish else set()
        expected = [f"    {i},{step},true,{'completed' if step in executed else 'skipped'}"
                    for i, step in enumerate(SKIP.split(","), 1)]
        require(step_count == str(len(expected)) and steps.splitlines() == expected,
                "Unexpected fixture pipeline steps")
    return newest, state


def origin_refs(origin, env):
    text = command(origin, env, "git", "--git-dir=.", "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split() for line in text.splitlines())


def instrument(origin):
    hook = origin / "hooks/reference-transaction"
    hook.write_text('#!/bin/sh\nif [ "$1" = committed ]; then cat >>transactions; fi\n')
    hook.chmod(0o700)
    (origin / "transactions").touch()


def publication(origin, branch, head):
    ref = "refs/heads/" + branch
    events = (origin / "transactions").read_text().splitlines()
    pr = json.loads((origin / (branch + ".json")).read_text())
    require(events == [f"{'0' * 40} {head} {ref}"] and pr["head"]["ref"] == branch and
            pr["head"]["sha"] == head, "Missing or unexpected publication evidence")
    return dict(ref_events=events, pr="observed", pr_url=pr["html_url"])


def record_attempt(origin, env, before, *, revision, stock_daemon, engine, action, branch, head,
                   admission, run_id, writes=None):
    after = origin_refs(origin, env)
    require((Path(env["NM_HOME"]) / "daemon.pid").read_text() == stock_daemon, "Stock daemon changed")
    identity = json.loads(stock_daemon)
    require(isinstance(identity, dict) and type(identity.get("pid")) is int and identity["pid"] > 0 and
            isinstance(identity.get("started_at"), str),
            "Expected a positive stock daemon PID and a start time")
    started = identity["started_at"]
    stamp = re.fullmatch(r"\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):\d{2}:\d{2}(?:\.(\d{1,9}))?"
                         r"(?:Z|[+-]\d{2}:[0-5]\d)", started, re.ASCII)
    if not stamp:
        raise RuntimeError("Expected an RFC3339 stock daemon start time")
    instant = datetime.fromisoformat(started)
    require(instant != datetime.min.replace(tzinfo=timezone.utc) or int(stamp[1] or 0),
            "Stock daemon start time is zero")
    require(admission != "accepted" or run_id, "Missing accepted run ID")
    changed = sorted(ref for ref in before.keys() | after.keys() if before.get(ref) != after.get(ref))
    evidence = dict(revision=revision, stock_daemon=identity, engine=engine, action=action,
                    branch=branch, head=head, admission=admission, run_id=run_id, origin=origin.name,
                    refs_before=before, refs_after=after, changed_refs=changed, pr="untested",
                    push="untested")
    if writes:
        evidence.update(writes, push="observed")
        require(after.get("refs/heads/" + branch) == head, "Origin does not match the submitted head")
    print("ATTEMPT " + json.dumps(evidence), flush=True)
    require(admission != "refused" or not changed, "Origin refs changed during a refused attempt")


def inside():
    require(Path("/.dockerenv").is_file(), "Run the probe in Docker with networking disabled")
    require(len(Path("/proc/net/route").read_text().splitlines()) == 1 and
            all(line.split()[-1] == "lo" for line in Path("/proc/net/ipv6_route").read_text().splitlines()),
            "Refusing to probe with external network routes")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="nm-") as tmp:
        probe(Path(tmp))


def install_services(root):
    ssh = root / "ssh"
    ssh.write_text("""#!/bin/sh
for arg do
    case "$arg" in
        "git-upload-pack 'probe/write.git'") exec git-upload-pack "$(dirname "$0")/fresh.git" ;;
        "git-receive-pack 'probe/write.git'") exec git-receive-pack "$(dirname "$0")/fresh.git" ;;
    esac
done
exit 1
""")
    ssh.chmod(0o700)
    gh = root / "gh"
    gh.write_text("""#!/usr/bin/env python3
import json
from pathlib import Path
import subprocess
import sys

origin = Path(__file__).parent / "fresh.git"
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    sys.exit(0)
if args == ["api", "--hostname", "github.com", "repos/probe/write/pulls/1"]:
    print((origin / "publish.json").read_text())
    sys.exit(0)
if args[args.index("--repo") + 1] != "probe/write":
    sys.exit(1)
if args[:2] == ["pr", "list"]:
    print("[]")
elif args[:2] == ["pr", "create"]:
    branch = args[args.index("--head") + 1]
    number = {"publish": 1, "control": 2}[branch]
    sha = subprocess.check_output(["git", "--git-dir=" + str(origin), "rev-parse",
                                   "refs/heads/" + branch], text=True).strip()
    repo = dict(full_name="probe/write", owner=dict(login="probe"))
    url = f"https://github.com/probe/write/pull/{number}"
    pr = dict(number=number, html_url=url, state="open", merged=False, base=dict(repo=repo),
              head=dict(ref=branch, sha=sha, repo=repo), title=args[args.index("--title") + 1],
              body=sys.stdin.read())
    with (origin / (branch + ".json")).open("x") as f:
        json.dump(pr, f)
    print(url)
elif args[:3] == ["pr", "view", "1"]:
    print((origin / "publish.json").read_text())
else:
    sys.exit(1)
""")
    gh.chmod(0o700)


def probe(root):
    home = root / "home"
    stock_home = root / "stock"
    home.mkdir()
    stock_home.mkdir()
    env = dict(PATH="/usr/local/bin:/usr/bin:/bin", HOME=str(home), NM_HOME=str(stock_home),
               XDG_STATE_HOME=str(root / "state"), XDG_CACHE_HOME=str(root / "cache"),
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file",
               GIT_TERMINAL_PROMPT="0", NO_MISTAKES_TELEMETRY="0", NO_MISTAKES_NO_UPDATE_CHECK="1")
    install_services(root)
    (home / ".profile").write_text(f"export PATH={root}:$PATH\n")
    env.update(PATH=f"{root}:" + env["PATH"], GIT_ALLOW_PROTOCOL="file:ssh")
    agent = root / "claude"
    disabled_agent = "#!/bin/sh\necho 'Model invocation disabled in handoff probe' >&2\nexit 88\n"
    agent.write_text(disabled_agent)
    agent.chmod(0o700)
    (stock_home / "config.yaml").write_text(f"agent: claude\nagent_path_override:\n  claude: {agent}\n")
    stock = FIXTURE / "stock"
    wrapper = FIXTURE / WRAPPER.name
    build = runpy.run_path(str(wrapper))
    os.environ["XDG_CACHE_HOME"] = env["XDG_CACHE_HOME"]
    cache = build["runtime"]()
    cache.mkdir(parents=True)
    shutil.copyfile(FIXTURE / "managed", cache / "no-mistakes")
    (cache / "no-mistakes").chmod(0o700)
    shutil.copyfile(FIXTURE / "LICENSE", cache / "LICENSE")

    def run(cwd, *args, expected=0, extra=None):
        return command(cwd, env | (extra or {}), *args, expected=expected).strip()

    def git(cwd, *args, expected=0):
        return run(cwd, "git", *args, expected=expected)

    def call(cwd, *args, expected=0):
        return json.loads(run(cwd, sys.executable, "-IB", FIXTURE / SOURCE_BUILD.name, wrapper, *args, expected=expected))

    def switch(cwd, action):
        preview = call(cwd, action)
        require(preview["status"] == "preview", f"Expected {action} preview")
        return call(cwd, action, "--accept", preview["digest"])

    def repository(name):
        origin = root / f"{name}.git"
        checkout = root / name
        git(root, "init", "--bare", "-q", "-b", "main", origin)
        git(root, "clone", "-q", origin, checkout)
        git(checkout, "config", "user.name", "fixture")
        git(checkout, "config", "user.email", "fixture")
        git(checkout, "commit", "-qm", "base", "--allow-empty")
        git(checkout, "push", "-q", "origin", "main")
        git(checkout, "remote", "set-head", "origin", "main")
        git(checkout, "checkout", "-qb", "task")
        git(checkout, "commit", "-qm", "task", "--allow-empty")
        return checkout, origin

    def init(cwd):
        run(cwd, stock, "init", "--skip-user-skill")
        return git(cwd, "remote", "get-url", "no-mistakes")

    def status(cwd, branch, gate, head, prior=None, *, publish=False):
        text = run(cwd, stock, "axi", "status", "--branch", branch)
        return inventory(text, Path(gate).stem, branch, head, prior, publish=publish)

    def completed(cwd, branch, gate, *, stale=False, publish=False):
        target = gate if stale else "no-mistakes"
        head = git(cwd, "rev-parse", "refs/heads/" + branch)
        if publish:
            payload = base64.b64encode(b"Disposable fixture").decode()
            skip = ",".join(step for step in SKIP.split(",") if step not in PUBLICATION_STEPS)
            git(cwd, "push", "-o", "no-mistakes.skip=" + skip,
                "-o", "no-mistakes.pr-title=" + payload, "-o", "no-mistakes.pr-body=" + payload,
                target, branch)
        else:
            git(cwd, "push", "-o", "no-mistakes.skip=" + SKIP, target, branch)
        until = time.monotonic() + 45
        while True:
            run_id, state = status(cwd, branch, gate, head, publish=publish)
            if state == "completed":
                return run_id, head
            require(state in ("pending", "running") and time.monotonic() < until,
                    f"Fixture run did not complete: {run_id} {state}")
            time.sleep(1)

    def managed(cwd, linked):
        require(switch(linked, "activate")["status"] == "managed", "Managed activation failed")
        info = call(cwd, "readiness")
        other = call(linked, "readiness")
        require(info["status"] == other["status"] == "managed" and info["gate"] == other["gate"],
                "Worktrees disagree about managed ownership")
        return info

    def reject_stock(cwd, gate):
        text = run(cwd, stock, "init", "--skip-user-skill", expected=1)
        require("another no-mistakes home" in text, "Stock init refused for an unexpected reason")
        require(git(cwd, "remote", "get-url", "no-mistakes") == gate, "Stock init changed the gate URL")

    def reject_managed(cwd, gate):
        info = call(cwd, "readiness")
        require(info["status"] == "upstream" and info["gate"] == gate,
                "Readiness did not recognize the stock gate")
        result = call(cwd, "activate", expected=2)
        require(result["route"] == "hold" and
                result["reason"] == "Leave the existing installation unchanged: Keep the existing upstream gate.",
                "Managed activation did not refuse the upstream registration")
        require(git(cwd, "remote", "get-url", "--all", "no-mistakes") == gate and
                git(cwd, "remote", "get-url", "--push", "--all", "no-mistakes") == gate,
                "Managed activation changed the stock remote")

    def linked_checkout(repo, name):
        path = root / name
        git(repo, "worktree", "add", "-qb", "linked", path)
        return path

    def stale_push(cwd, gate, origin):
        before = origin_refs(origin, env)
        run_id, head = completed(cwd, "linked", gate, stale=True)
        require(git(cwd, "--git-dir=" + gate, "rev-parse", "refs/heads/linked") ==
                head, "Stock hook did not accept the stale path")
        record_attempt(origin, env, before, revision=build["REV"], stock_daemon=daemon_pid, engine="stock",
                       action="stale-push", branch="linked", head=head, admission="accepted", run_id=run_id)
        print(f"BLOCKER: inactive stock accepted a ref and completed run {run_id}", flush=True)
        return run_id, head

    run(root, "uname", "-m")
    run(root, "git", "--version")
    run(root, stock, "--version")
    run(root, stock, "--help")
    run(root, stock, "eject", "--help")
    first, first_origin = repository("first")
    second, _ = repository("second")
    first_gate = init(first)
    second_gate = init(second)
    prior, head = completed(first, "task", first_gate)
    second_initial, _ = completed(second, "task", second_gate)
    daemon_pid = (stock_home / "daemon.pid").read_text()

    def second_unchanged():
        return (git(second, "remote", "get-url", "--all", "no-mistakes") == second_gate and
                git(second, "remote", "get-url", "--push", "--all", "no-mistakes") == second_gate and
                (stock_home / "daemon.pid").read_text() == daemon_pid)

    def second_checkpoint(branch, earlier_runs):
        require(second_unchanged(), "The unrelated stock repository or its daemon changed")
        git(second, "checkout", "-qb", branch)
        git(second, "commit", "-qm", branch, "--allow-empty")
        run_id, submitted = completed(second, branch, second_gate)
        require(run_id not in earlier_runs and
                git(second, "--git-dir=" + second_gate, "rev-parse", "refs/heads/" + branch) == submitted,
                "The unrelated stock repository did not record the new ref and run")
        require(second_unchanged(), "The unrelated stock repository or its daemon changed")
        print(f"CONTROL: {branch} completed run {run_id} on stock daemon PID {daemon_pid.strip()}", flush=True)
        return run_id

    linked = linked_checkout(first, "first-linked")
    reject_managed(linked, first_gate)

    print("TEST ONLY: change the fixture remote while retaining the stock registration", flush=True)
    git(first, "remote", "remove", "no-mistakes")
    first_managed = managed(first, linked)
    clone = root / "clone"
    git(root, "clone", "-q", first_origin, clone)
    require(call(clone, "readiness")["status"] == "off" and git(clone, "remote") == "origin",
            "Independent clone inherited the managed gate")
    print("ROUTING first=managed first-linked=managed clone=off", flush=True)
    reject_stock(linked, first_managed["gate"])
    before = origin_refs(first_origin, env)
    run(first, stock, "rerun", "--intent", "Disposable fixture")
    replacement, _ = status(first, "task", first_gate, head, prior)
    record_attempt(first_origin, env, before, revision=build["REV"], stock_daemon=daemon_pid, engine="stock",
                   action="rerun", branch="task", head=head, admission="accepted", run_id=replacement)
    linked_run, linked_head = stale_push(linked, first_gate, first_origin)
    second_midpoint = second_checkpoint("after", (second_initial,))

    require(switch(linked, "deactivate")["status"] == "off", "Managed deactivation failed")
    require(init(linked) == first_gate, "Stock did not reclaim the saved registration")
    reclaimed, _ = status(first, "task", first_gate, head, prior)
    require(reclaimed == replacement, "Stock reclaim changed the newest run")
    require(status(linked, "linked", first_gate, linked_head) == (linked_run, "completed"),
            "Stock reclaim did not preserve the completed linked run")

    fresh, fresh_origin = repository("fresh")
    instrument(fresh_origin)
    git(fresh, "remote", "set-url", "origin", "git@github.com:probe/write.git")
    control = git(fresh, "rev-parse", "task")
    git(fresh, "push", "origin", "task:control")
    run(fresh, "gh", "pr", "create", "--head", "control", "--repo", "probe/write", "--title", "control")
    print("WRITE_CONTROL " + json.dumps(publication(fresh_origin, "control", control)), flush=True)
    (fresh_origin / "transactions").write_text("")
    fresh_linked = linked_checkout(fresh, "fresh-linked")
    fresh_managed = managed(fresh, fresh_linked)
    reject_stock(fresh_linked, fresh_managed["gate"])
    require(switch(fresh_linked, "deactivate")["status"] == "off", "Managed deactivation failed")
    fresh_gate = init(fresh_linked)
    completed(fresh, "task", fresh_gate)
    text = run(fresh, fresh_managed["binary"], "axi", "status", "--branch", "task",
               extra=fresh_managed["environment"], expected=2)
    require("inactive managed generation" in text, "Retained managed binary refused for another reason")
    linked_head = git(fresh_linked, "rev-parse", "refs/heads/linked")
    before = origin_refs(fresh_origin, env)
    text = run(fresh_linked, "git", "push", fresh_managed["gate"], "linked", expected=1,
               extra={"NM_HOME": ""})
    require("inactive managed generation" in text, "Retained managed hook refused for another reason")
    git(fresh_linked, "--git-dir=" + fresh_managed["gate"], "show-ref", "--verify", "--quiet",
        "refs/heads/linked", expected=1)
    record_attempt(fresh_origin, env, before, revision=build["REV"], stock_daemon=daemon_pid, engine="managed",
                   action="retained-hook", branch="linked", head=linked_head, admission="refused", run_id=None)
    reject_managed(fresh_linked, fresh_gate)
    git(fresh, "remote", "remove", "no-mistakes")
    managed(fresh, fresh_linked)
    stale_push(fresh_linked, fresh_gate, fresh_origin)
    require(not (fresh_origin / "transactions").read_text(), "Unexpected write before publication")
    print("TEST ONLY: simulated Review on an inactive stock hook", flush=True)
    git(fresh, "checkout", "-qb", "publish")
    (fresh / "fixture.txt").write_text("probe\n")
    git(fresh, "add", "fixture.txt")
    git(fresh, "commit", "-qm", "publication fixture")
    before = origin_refs(fresh_origin, env)
    agent.write_text("""#!/bin/sh
cat >/dev/null
echo '{"type":"result","subtype":"success","result":"ok","structured_output":{"findings":[],"risk_level":"low","risk_rationale":"fixture","risk_scope":"source-or-external","reviewed_paths":["fixture.txt"]}}'
""")
    try:
        run_id, head = completed(fresh, "publish", fresh_gate, stale=True, publish=True)
    finally:
        agent.write_text(disabled_agent)
    record_attempt(fresh_origin, env, before, revision=build["REV"], stock_daemon=daemon_pid, engine="stock",
                   action="stale-push-simulated-review", branch="publish", head=head, admission="accepted",
                   run_id=run_id, writes=publication(fresh_origin, "publish", head))
    second_checkpoint("after-managed-first", (second_initial, second_midpoint))

    require(all(not (home / name / "skills").exists() for name in (".agents", ".claude")),
            "An agent skill directory was written")
    run(root, stock, "daemon", "stop")
    print("RESULT blocked: the pinned stock engine has no proven reversible repository exclusion", flush=True)


def docker_probe(bundle):
    result = subprocess.run(["docker", "run", "--rm", "--pull=never", "--platform", "linux/amd64",
                             "--network", "none", "--mount", f"type=bind,source={bundle},target=/fixture,readonly",
                             IMAGE, "env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin",
                             "python3", "-IB", "/fixture/probe.py", "--inside"], check=False)
    if result.returncode != 10:
        raise RuntimeError(f"Container did not complete the blocker experiment (exit {result.returncode})")
    return 1


def main():
    if sys.argv[1:] == ["--inside"]:
        inside()
        return 10
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="Pinned upstream tar.gz")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="stock-handoff-") as tmp:
        work = Path(tmp)
        bundle = work / "bundle"
        bundle.mkdir()
        build_inputs(args.archive, work, bundle)
        return docker_probe(bundle)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Probe incomplete: {error}", file=sys.stderr)
        sys.exit(2)
