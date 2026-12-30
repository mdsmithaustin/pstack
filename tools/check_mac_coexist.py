#!/usr/bin/env python3
"""Check that stock no-mistakes and PStack Gatekeeper coexist under one macOS account."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = Path("poteto-mode/scripts/no-mistakes.py")
field = runpy.run_path(str(ROOT / "skills" / WRAPPER))["field"]
HANDOFF = runpy.run_path(str(ROOT / "tools/check_stock_handoff.py"))
command, require, inventory, SKIP = (HANDOFF[name] for name in ("command", "require", "inventory", "SKIP"))
verify_skills = runpy.run_path(str(ROOT / "tools/check_gate_upgrade.py"))["verify_skills"]
HOLD = "Leave the existing installation unchanged: Keep the existing upstream gate."


def gate_services(pid=None):
    listing = subprocess.run(["/bin/launchctl", "list"], capture_output=True, text=True, check=True).stdout
    return {row.split("\t")[-1] for row in listing.splitlines()[1:]
            if (pid is None or row.startswith(f"{pid}\t")) and ("no-mistakes" in row or "gatekeeper" in row)}


def cleanup(error, *steps):
    for step in steps:
        try:
            step()
        except Exception as caught:
            print(f"Cleanup failed: {caught}", file=sys.stderr, flush=True)
            error = error or caught
    if error:
        raise error


def probe(root, stock_input, release_input, next_input):
    home, bin_dir, skills = root / "home", root / "bin", root / "skills"
    home.mkdir()
    bin_dir.mkdir()
    stock = bin_dir / "no-mistakes"
    shutil.copyfile(stock_input, stock)
    stock.chmod(0o700)
    release = root / "release"
    shutil.copyfile(release_input, release)
    for name in ("anyharness", "poteto-mode", "gatekeeper"):
        shutil.copytree(ROOT / "skills" / name, skills / name)
    wrapper = skills / WRAPPER
    # A scratch copy of the client and its manifest selects the next release through the supported wrapper.
    next_wrapper = root / "next" / WRAPPER.name
    next_wrapper.parent.mkdir()
    shutil.copyfile(wrapper, next_wrapper)
    shutil.copytree(wrapper.with_suffix(""), next_wrapper.with_suffix(""))
    contract = next_input / "gatekeeper.json"
    shutil.copyfile(contract, next_wrapper.with_suffix("") / contract.name)
    next_release = root / "next-release"
    asset = json.loads(contract.read_bytes())["targets"]["darwin-arm64"]["binary"]["name"]
    shutil.copyfile(next_input / asset, next_release)

    for name in ("claude", "codex"):
        agent = bin_dir / name
        agent.write_text("#!/bin/sh\necho 'Model invocation disabled in coexistence check' >&2\nexit 88\n")
        agent.chmod(0o700)
    stock_home = home / ".no-mistakes"
    stock_home.mkdir()
    (stock_home / "config.yaml").write_text(f"agent: claude\nagent_path_override:\n  claude: {bin_dir / 'claude'}\n")
    sentinel = home / ".agents/skills/no-mistakes/SKILL.md"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"operator edit")
    (home / ".agents/anyharness-models.md").write_text(
        "## codex\ntrail-reviewer: reader@high\nfeature: builder@medium\njudgment-and-prose: writer@low\n")
    intent = root / "intent.md"
    intent.write_text("Disposable coexistence fixture\n")
    env = dict(PATH=f"{bin_dir}:/usr/bin:/bin", HOME=str(home), XDG_STATE_HOME=str(root / "s"),
               XDG_CACHE_HOME=str(root / "c"), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
               NO_MISTAKES_NO_UPDATE_CHECK="1", NO_MISTAKES_TELEMETRY="0")

    def run(cwd, *args, expected=0, extra=None):
        return command(cwd, env | (extra or {}), *args, expected=expected).strip()

    def git(cwd, *args):
        return run(cwd, "git", *args)

    def call(cwd, *args, client=wrapper, expected=0):
        return json.loads(run(cwd, sys.executable, "-IB", client, *args, expected=expected))

    def readiness(cwd):
        info = call(cwd, "readiness")
        require(info["branch"] == git(cwd, "symbolic-ref", "--short", "HEAD"),
                f"{cwd.name} readiness names another branch")
        return info

    def switch(cwd, action, client=wrapper):
        preview = call(cwd, action, client=client)
        require(preview["status"] == "preview", f"Expected a {action} preview")
        return call(cwd, action, "--accept", preview["digest"], client=client)

    def repository(name):
        origin, checkout = root / f"{name}.git", root / name
        git(root, "init", "--bare", "-q", "-b", "main", origin)
        git(root, "clone", "-q", origin, checkout)
        git(checkout, "config", "user.name", "fixture")
        git(checkout, "config", "user.email", "fixture")
        git(checkout, "commit", "-qm", "base", "--allow-empty")
        git(checkout, "push", "-q", "origin", "main")
        git(checkout, "remote", "set-head", "origin", "main")
        git(checkout, "checkout", "-qb", "task")
        git(checkout, "commit", "-qm", "task", "--allow-empty")
        linked = root / f"{name}-linked"
        git(checkout, "worktree", "add", "-qb", "linked", linked)
        return checkout, linked

    def admitted(cwd, branch, gate, binary=stock, extra=None, launch=None):
        head = git(cwd, "rev-parse", "refs/heads/" + branch)
        if launch:
            run(cwd, binary, "axi", "run", "--intent-file", intent, *launch, "--skip", SKIP, extra=extra)
        else:
            git(cwd, "push", "-o", "no-mistakes.skip=" + SKIP, "no-mistakes", branch)
        until = time.monotonic() + 45
        while True:
            text = run(cwd, binary, "axi", "status", "--branch", branch, extra=extra)
            run_id, state = inventory(text, Path(gate).stem, branch, head)
            if state == "completed":
                return run_id
            require(state in ("pending", "running") and time.monotonic() < until,
                    f"Run {run_id} did not complete: {state}")
            time.sleep(1)

    def alive(pid_file):
        identity = json.loads(pid_file.read_text())
        os.kill(identity["pid"], 0)
        return identity

    run(root, stock, "--version")
    first, first_linked = repository("stock")
    second, second_linked = repository("gk")
    config = {checkout: (checkout / ".git/config").read_bytes() for checkout in (first, second)}

    def stock_unchanged(label):
        """GC-3 "Gatekeeper installation, upgrade, rollback and removal leave NoMistakes operational."
        Stock still works with its original state, daemon and routing."""
        require((first / ".git/config").read_bytes() == config[first], "Stock routing changed")
        for checkout in (first, first_linked):
            info = readiness(checkout)
            require(info["status"] == "upstream" and info["gate"] == stock_gate and
                    info["upstream_binary"] == str(stock), "Stock checkout lost its upstream owner")
        branch = "stock-" + label
        git(first, "checkout", "-qb", branch)
        git(first, "commit", "-qm", branch, "--allow-empty")
        run_id = admitted(first, branch, stock_gate)
        require(run_id not in stock_runs, "Stock did not record a new run")
        stock_runs.append(run_id)
        require(alive(stock_home / "daemon.pid") == stock_daemon, "Stock daemon changed")
        require(run(first, stock, "daemon", "status").startswith("● daemon running"), "Stock daemon stopped")
        print(f"STOCK {label}: run {run_id} on daemon PID {stock_daemon['pid']}", flush=True)

    services = gate_services()
    stock_label = "com.kunchenguid.no-mistakes.daemon." + hashlib.sha256(str(stock_home).encode()).hexdigest()[:8]
    require(stock_label not in services, "Stock fixture label already in use")
    print("HOST no-mistakes services before: " + json.dumps(sorted(services)), flush=True)
    managed_home = None
    failure = None
    try:
        run(first, stock, "init", "--skip-user-skill")
        stock_gate = git(first, "remote", "get-url", "no-mistakes")
        stock_runs = [admitted(first, "task", stock_gate)]
        stock_daemon = alive(stock_home / "daemon.pid")
        config[first] = (first / ".git/config").read_bytes()
        require(len(gate_services() - services) == 1, "Expected one fixture stock service")
        stock_unchanged("before")
        call(second, "prepare", "--prebuilt", release)
        require(switch(second, "activate")["status"] == "managed", "Activation failed")
        stock_unchanged("installed")

        def owners():
            """GC-2 "Each repository consistently selects its own gate across linked worktrees."
            Each pair agrees on one distinct owner."""
            pairs = {}
            for checkout, linked in ((first, first_linked), (second, second_linked)):
                main_info, linked_info = (readiness(path) for path in (checkout, linked))
                require(main_info["status"] == linked_info["status"] and main_info["gate"] == linked_info["gate"],
                        f"{checkout.name} worktrees disagree about the gate")
                pairs[checkout.name] = main_info
            require(pairs["stock"]["status"] == "upstream" and pairs["gk"]["status"] == "managed" and
                    pairs["stock"]["gate"] != pairs["gk"]["gate"], "Repositories do not own distinct gates")
            print("ROUTING " + json.dumps({name: (info["status"], info["gate"]) for name, info in pairs.items()}),
                  flush=True)
            return pairs["gk"]

        info = owners()
        managed_home = Path(info["environment"]["NM_HOME"])
        managed = info["environment"]

        # GC-1 "Both installed products can operate concurrently."
        # Both live gates operate independently.
        plan = ("plan", "--endpoint", "pr", "--harness", "codex", "--builder", "feature")
        digest = call(second, *plan)["digest"]
        launch = call(second, *plan, "--accept", digest)["arguments"]
        managed_run = admitted(second, "task", info["gate"], info["binary"], managed, launch)
        managed_daemon = alive(managed_home / "daemon.pid")
        require(managed_daemon["pid"] != stock_daemon["pid"], "Both gates share a daemon")
        stock_unchanged("concurrent")
        require(alive(managed_home / "daemon.pid") == managed_daemon, "Managed daemon changed")
        require(run(second, info["binary"], "daemon", "status", extra=managed).startswith("● daemon running"),
                "Managed daemon stopped")
        print(f"CONCURRENT stock PID {stock_daemon['pid']} managed PID {managed_daemon['pid']} "
              f"managed run {managed_run} services {sorted(gate_services() - services)}", flush=True)

        # GC-5 "`/gatekeeper` correctly identifies and operates within each environment."
        # Owner and status match each checkout.
        for checkout in (first, first_linked, second, second_linked):
            ready = readiness(checkout)
            require(run(checkout, sys.executable, "-IB", skills / "gatekeeper/scripts/check-references.py")
                    == "Both Poteto Mode references match.", "Gatekeeper references differ")
            binary, extra = ((ready["upstream_binary"], {}) if ready["status"] == "upstream"
                             else (ready["binary"], ready["environment"]))
            text = run(checkout, binary, "axi", "status", "--branch", ready["branch"], extra=extra)
            scope = text.split("\ninventory_complete:", 1)[0]
            require(field(scope, "  repository_id") == Path(ready["gate"]).stem,
                    f"{checkout.name} inventory names another repository")
            require(field(scope, "  branch") == ready["branch"],
                    f"{checkout.name} inventory names another branch")
            print(f"SHORTCUT {checkout.name}: {ready['status']} {binary}", flush=True)

        # GC-4 "Both products refuse conflicting ownership."
        # Refusal with original routes intact.
        routes = (second / ".git/config").read_bytes()
        refusal = run(second_linked, stock, "init", "--skip-user-skill", expected=1)
        require("another no-mistakes home" in refusal and (second / ".git/config").read_bytes() == routes,
                "Stock init did not refuse the managed gate unchanged")
        print("REFUSED stock init: another no-mistakes home", flush=True)
        hold = call(first_linked, "activate", expected=2)
        require(hold["route"] == "hold" and hold["reason"] == HOLD, "Activation did not refuse the stock gate")
        require((first / ".git/config").read_bytes() == config[first], "Activation changed stock routing")
        print("REFUSED managed activation: " + hold["reason"], flush=True)

        run(second, info["binary"], "daemon", "stop", extra=managed)
        call(second, "prepare", "--prebuilt", next_release, client=next_wrapper)
        upgraded = switch(second, "upgrade", next_wrapper)
        require(upgraded["status"] == "managed" and upgraded["build"] != info["build"], "Upgrade failed")
        require(owners()["generation"] == upgraded["generation"], "Worktrees missed the upgrade")
        stock_unchanged("upgraded")
        restored = switch(second, "rollback", next_wrapper)
        require(restored["generation"] == info["generation"] and restored["build"] == info["build"],
                "Rollback did not restore the first generation")
        owners()
        stock_unchanged("rolled-back")
        require(switch(second, "deactivate")["status"] == "off", "Deactivation failed")
        require((second / ".git/config").read_bytes() == config[second], "Deactivation left managed routing")
        stock_unchanged("removed")
        verify_skills(home, seeded=True)
        print(f"RESULT passed: stock runs {len(stock_runs)}", flush=True)
    except Exception as caught:
        failure = caught
    finally:
        def stop_fixture(folder, binary, action):
            pid_file = folder / "daemon.pid"
            for path in (home, folder, binary, pid_file, folder / "socket"):
                require(path.resolve() == path and root in path.parents, f"Unsafe fixture path: {path}")
            if action == "uninstall":
                if stock_label not in gate_services():
                    return
                if stock_label in gate_services("-"):
                    target = f"gui/{os.getuid()}/{stock_label}"
                    record = subprocess.run(["/bin/launchctl", "print", target], capture_output=True,
                                            text=True, check=True, timeout=90).stdout
                    argv = "\n\t\t".join((str(binary), "daemon", "run", "--root", str(folder)))
                    require(f"\n\tprogram = {binary}\n" in record
                            and f"\n\targuments = {{\n\t\t{argv}\n\t}}\n" in record
                            and "\n\tpid = " not in record, "Unexpected stopped stock launchd agent")
                    run(root, binary, "daemon", action, extra={"NM_HOME": str(folder)})
                    return
            pid = json.loads(pid_file.read_text())["pid"]
            require(type(pid) is int and pid > 0, "Invalid fixture daemon PID")
            process = run(root, "/bin/ps", "-ww", "-p", pid, "-o", "command=")
            require(process == f"{binary} daemon run --root {folder}", f"Unexpected daemon for {folder}")
            if action == "uninstall":
                require(stock_label in gate_services(pid),
                        "Stock launchd agent does not match the fixture daemon")
            run(root, binary, "daemon", action, "--force", extra={"NM_HOME": str(folder)})

        def stop_managed():
            if managed_home and (managed_home / "daemon.pid").exists():
                stop_fixture(managed_home, managed_home / "no-mistakes", "stop")

        def unchanged_services():
            left = gate_services()
            print("HOST no-mistakes services after: " + json.dumps(sorted(left)), flush=True)
            require(left == services, "Host gate services changed")

        cleanup(failure, stop_managed, lambda: stop_fixture(stock_home, stock, "uninstall"), unchanged_services)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock", type=Path, required=True, help="Copy of the installed stock no-mistakes")
    parser.add_argument("--release", type=Path, required=True, help="Pinned pstack-gatekeeper-darwin-arm64 asset")
    parser.add_argument("--next", type=Path, required=True,
                        help="Directory with the next gatekeeper.json and its darwin-arm64 asset")
    args = parser.parse_args()
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "Run on Apple silicon macOS")
    require(sys.version_info >= (3, 12), "Use Python 3.12 or later")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="gkc-") as tmp:
        probe(Path(tmp).resolve(), args.stock, args.release, args.next)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Coexistence check failed: {error}", file=sys.stderr)
        sys.exit(1)
