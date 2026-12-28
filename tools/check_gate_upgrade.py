"""Exercise managed gate upgrades and rollbacks in a disposable repository."""
from contextlib import closing
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile

WRAPPER = Path("skills/poteto-mode/scripts/no-mistakes.py")
# The first PR introduces the wrapper. Its parent has no suite to extract.
PILOT_REV = "a409f1eb5702f7a714c64d5e323349fdfbc24fd7"
PILOT_SHA = "b0b74842f39acae7c1ffb430c548ec3e6213ddeab3d5c2c3b39c978659101570"
SOURCES = {
    "91d52d7b96068808cfc2f49c872b81957028a3fc": "https://github.com/mdsmithaustin/pstack-builds/releases/download/"
                                                "gatekeeper-macos-arm64-f640bc52f/no-mistakes-91d52d7b.tar.gz",
}


def retained_source(wrapper, directory):
    url = SOURCES.get(wrapper["REV"])
    if not url:
        raise ValueError(f"No retained no-mistakes source for {wrapper['REV']}. Retain it before pinning.")
    archive = directory / (wrapper["REV"] + ".tar.gz")
    subprocess.run(["curl", "--disable", "-fsSL", "--max-time", "120", "-o", archive, url], check=True)
    return archive


def base_wrapper(repo, base, candidate, directory):
    if not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("Expected an immutable pull request base SHA")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo)

    previous = directory / WRAPPER.name
    previous.with_suffix("").mkdir(parents=True)
    if git("ls-tree", base, "--", str(WRAPPER)):
        for name in ("no-mistakes.py", "no-mistakes/managed.py", "no-mistakes/anyharness.patch",
                     "no-mistakes/LICENSE"):
            (directory / name).write_bytes(git("show", f"{base}:{WRAPPER.parent / name}"))
    else:
        print("First managed release. Reconstructing the previous pilot pin.", flush=True)
        patch = candidate["PATCH"]
        if hashlib.sha256(patch.read_bytes()).hexdigest() != "e3ff70a7b2a22ed1e162ad214b686944add4f139b1e9d5ff8deb85ed21e57ccf":
            raise ValueError("Cannot reconstruct the pilot with a different patch")
        shutil.copytree(patch.parent, previous.with_suffix(""), dirs_exist_ok=True)
        source = Path(candidate["__file__"]).read_text()
        previous.write_text(source.replace(candidate["REV"], PILOT_REV).replace(candidate["SHA256"], PILOT_SHA))
    return previous


def pending_upgrade(home, call, candidate):
    with closing(sqlite3.connect(home / "state.sqlite")) as db:
        db.execute("""INSERT INTO runs(id, repo_id, branch, head_sha, base_sha, created_at, updated_at)
                      SELECT 'pending-check', id, 'topic', 'head', 'base', 1, 1 FROM repos""")
        db.commit()
    try:
        call(candidate, "upgrade")
    except subprocess.CalledProcessError as error:
        if error.returncode != 2 or "Resolve custody for run 'pending-check'" not in json.loads(error.output)["reason"]:
            raise
    else:
        raise ValueError("Upgrade ignored pending work")
    with closing(sqlite3.connect(home / "state.sqlite")) as db:
        db.execute("UPDATE runs SET status='cancelled' WHERE id='pending-check'")
        db.commit()


def verify_profiles(binary, cwd, env, repo):
    profile = dict(agent="codex", model="review", effort="high", pstack=dict(
        repo=repo, builder=dict(agent="claude", model="build", effort="medium"),
        prose=dict(agent="grok", model="write", effort="high")))
    subprocess.run([binary, "pstack-check", json.dumps(profile)], cwd=cwd, env=env, check=True)
    profile["pstack"]["builder"]["effort"] = ""
    result = subprocess.run([binary, "pstack-check", json.dumps(profile)], cwd=cwd, env=env,
                            capture_output=True, text=True)
    if result.returncode != 2 or "invalid or conflicting pstack profiles" not in result.stderr:
        raise ValueError("Expected profile rejection for missing builder effort")


def verify_skills(root, *, seeded):
    for agent in (root / ".agents", root / ".claude"):
        skills = agent / "skills"
        if agent.is_symlink():
            raise ValueError("Linked agent directory")
        if not seeded or agent.name == ".claude":
            if os.path.lexists(skills):
                raise ValueError("Unexpected agent skills")
            continue
        original = skills / "no-mistakes"
        sentinel = original / "SKILL.md"
        if (not stat.S_ISDIR(skills.lstat().st_mode) or list(skills.iterdir()) != [original]
                or not stat.S_ISDIR(original.lstat().st_mode) or list(original.iterdir()) != [sentinel]
                or not stat.S_ISREG(sentinel.lstat().st_mode) or sentinel.read_bytes() != b"operator edit"):
            raise ValueError("Agent skills changed")


def round_trip(previous, candidate, old, new, *, package=None):
    # Keep the Unix socket path short, even on a runner with a long workspace path.
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        checkout = root / "project"
        checkout.mkdir()
        env = dict(PATH=os.environ["PATH"], HOME=str(root), XDG_STATE_HOME=str(root / "state"),
                   XDG_CACHE_HOME=os.environ["XDG_CACHE_HOME"], GIT_ALLOW_PROTOCOL="", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, NO_MISTAKES_TELEMETRY="0")

        if package:
            unrelated = root / "unrelated"
            unrelated.mkdir(mode=0o700)
            gate = runpy.run_path(str(candidate))
            digest = gate["managed"]().file_hash
            sentinel = root / ".agents/skills/no-mistakes/SKILL.md"
            sentinel.parent.mkdir(parents=True)
            sentinel.write_bytes(b"operator edit")
            (root / ".agents/anyharness-models.md").write_text(
                "## codex\ntrail-reviewer: reader@high\nfeature: builder@medium\njudgment-and-prose: writer@low\n")

        def run(*args, extra=None):
            return subprocess.check_output(args, cwd=checkout, text=True, env=dict(env, **(extra or {})))

        def call(wrapper, *args, extra=None):
            try:
                return json.loads(run(sys.executable, "-IB", wrapper, *args, extra=extra))
            finally:
                if package:
                    verify_skills(root, seeded=True)

        def change(wrapper, action):
            preview = call(wrapper, action)
            if preview["status"] != "preview":
                raise ValueError(f"Missing {action} preview")
            if package and action == "upgrade" and "PStack Gatekeeper" not in preview["effect"]:
                raise ValueError("Upgrade preview omitted the candidate name")
            return call(wrapper, action, "--accept", preview["digest"])

        def verify(wrapper, expected):
            info = call(wrapper, "readiness")
            if info["status"] != "managed" or (info["revision"], info["build"]) != expected:
                raise ValueError(f"Expected managed revision {expected}")
            inventory = run(info["binary"], "axi", "status", "--branch", "main", extra=info["environment"])
            if "branch-publication.v1" not in inventory:
                raise ValueError("Cannot read the managed gate's branch inventory")
            if package:
                if ("PStack Gatekeeper" in info["reason"]) != (expected == new):
                    raise ValueError("Readiness identified the wrong gate")
                if expected == new:
                    verify_profiles(info["binary"], checkout, env | info["environment"], Path(info["gate"]).stem)
                    for endpoint in ("push", "pr"):
                        args = ("plan", "--harness", "codex", "--builder", "feature", "--endpoint", endpoint)
                        flags = ["--no-publish-intent"]
                        if endpoint == "push":
                            flags.extend(["--skip", "pr"])
                        expected_profile = dict(agent="codex", model="reader", effort="high", pstack=dict(
                            repo=Path(info["gate"]).stem, builder=dict(agent="codex", model="builder", effort="medium"),
                            prose=dict(agent="codex", model="writer", effort="low")))
                        for ambient in ({}, {"NM_HOME": str(unrelated)}):
                            preview = call(wrapper, *args, extra=ambient)
                            plan = call(wrapper, *args, "--accept", preview["digest"], extra=ambient)
                            arguments = plan["arguments"]
                            if (plan["binary"] != info["binary"] or plan["environment"] != info["environment"]
                                    or plan["endpoint"] != endpoint or arguments[0] != "--pstack-profiles"
                                    or json.loads(arguments[1]) != expected_profile or arguments[2:] != flags):
                                raise ValueError("Managed plan changed the selection or endpoint flags")
                    help_text = run(info["binary"], "runs", "--help", extra=info["environment"])
                    if "Execution is trial-only." not in help_text:
                        raise ValueError("Managed help omitted the trial restriction on runs")
                    refusal = subprocess.run([info["binary"], "runs"], cwd=checkout, env=env | info["environment"],
                                             capture_output=True, text=True)
                    if refusal.returncode != 2 or "cannot run this command in managed mode" not in refusal.stderr:
                        raise ValueError("Expected managed refusal of trial-only runs")
                scope = inventory.split("\ninventory_complete:", 1)[0]
                if (gate["snapshot"](inventory) or gate["field"](scope, "  branch") != "main"
                        or gate["field"](scope, "  repository_id") != Path(info["gate"]).stem):
                    raise ValueError("Unexpected branch inventory")
            return Path(info["environment"]["NM_HOME"])

        run("git", "init", "-q", "-b", "main")
        run("git", "-c", "user.name=fixture", "-c", "user.email=fixture",
            "commit", "-qm", "base", "--allow-empty")
        run("git", "remote", "add", "origin", str(root / "offline.git"))
        run("git", "update-ref", "refs/remotes/origin/main", "HEAD")
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        config = checkout / ".git/config"
        before = config.read_bytes()
        if call(candidate, "readiness")["status"] != "off":
            raise ValueError("New checkout was enrolled without approval")
        change(previous, "activate")
        first = verify(previous, old)
        if package:
            run("git", "worktree", "add", "-q", "-b", "topic", root / "linked")
            checkout = root / "linked"
            pending_upgrade(first, call, candidate)
            original = config.read_bytes()
            executable = digest(first / "no-mistakes")
        history = (first / "state.sqlite").read_bytes()
        change(candidate, "upgrade")
        second = verify(candidate, new)
        if second == first:
            raise ValueError("Upgrade reused the previous gate")
        if package:
            if not filecmp.cmp(package / "pstack-gatekeeper", second / "no-mistakes", shallow=False):
                raise ValueError("Installed binary differs from the package")
            checkout = root / "project"
            if verify(candidate, new) != second:
                raise ValueError("Worktrees disagree about the active generation")
        env["XDG_CACHE_HOME"] = str(root / "empty")
        change(candidate, "rollback")
        if verify(candidate, old) != first or (first / "state.sqlite").read_bytes() != history:
            raise ValueError("Rollback did not restore the previous gate and database")
        if package and (config.read_bytes() != original or digest(first / "no-mistakes") != executable):
            raise ValueError("Rollback changed the original executable or Git settings")
        change(candidate, "deactivate")
        if config.read_bytes() != before or call(candidate, "readiness")["status"] != "off":
            raise ValueError("Deactivation did not restore the checkout")

        stock = root / ".no-mistakes/repos/stock.git"
        run("git", "init", "--bare", "-q", stock)
        for name in ("pre-receive", "post-receive"):
            (stock / "hooks" / name).touch(mode=0o700)
        run("git", "remote", "add", "no-mistakes", stock)
        registered = config.read_bytes()
        registration = call(candidate, "readiness")
        if registration["status"] != "upstream" or (package and "upstream no-mistakes" not in registration["reason"]):
            raise ValueError("Existing upstream gate was not recognized")
        try:
            call(candidate, "activate")
        except subprocess.CalledProcessError as error:
            if error.returncode != 2 or json.loads(error.output)["route"] != "hold":
                raise
        else:
            raise ValueError("Candidate offered to replace an upstream registration")
        if config.read_bytes() != registered:
            raise ValueError("Candidate modified an upstream registration")


def check(repo, base, wrapper):
    candidate = runpy.run_path(str(wrapper))
    with tempfile.TemporaryDirectory() as tmp:
        previous = base_wrapper(repo, base, candidate, Path(tmp))
        prior = runpy.run_path(str(previous))
        if prior["REV"] == candidate["REV"] and prior["SHA256"] != candidate["SHA256"]:
            raise ValueError("Source digest changed without a new revision")
        old = prior["REV"], prior["runtime"]().name
        new = candidate["REV"], candidate["runtime"]().name
        if old == new:
            return {"status": "unchanged", "base": base}
        print(f"Testing no-mistakes {old} -> {new} -> {old}", flush=True)
        # The base wrapper downloads upstream source on a cache miss. Build from the retained copy instead.
        prior["prepare"].__globals__["download"] = lambda work: retained_source(prior, work)
        prior["prepare"]()
        round_trip(previous, wrapper, old, new)
        return {"status": "passed", "base": base, "from": old[0], "to": new[0],
                "previous_build": old[1], "candidate_build": new[1]}


def isolated_round_trip(source, pilot, package):
    previous = source / WRAPPER
    launcher = package / "bin/pstack-gatekeeper"
    receipt = json.loads((package / "receipt.json").read_bytes())
    digest = runpy.run_path(str(previous))["managed"]().file_hash
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        main = root / "main"
        main.mkdir()
        linked = root / "linked"
        cache = root / "cache"
        env = dict(PATH=os.environ["PATH"], HOME=str(root), XDG_STATE_HOME=str(root / "s"),
                   XDG_CACHE_HOME=str(cache), GIT_ALLOW_PROTOCOL="", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull)

        def run(*args, cwd=main):
            return subprocess.check_output(args, cwd=cwd, env=env, text=True)

        def call(wrapper, *args, cwd=linked):
            return json.loads(run(sys.executable, "-IB", wrapper, *args, cwd=cwd))

        def change(wrapper, action, cwd):
            plan = call(wrapper, action, cwd=cwd)
            if plan["status"] != "preview":
                raise ValueError(f"Missing {action} preview")
            return call(wrapper, action, "--accept", plan["digest"], cwd=cwd)

        build = json.loads((pilot / "build.json").read_text())
        client = root / previous.name
        shutil.copyfile(previous, client)
        shutil.copytree(previous.with_suffix(""), client.with_suffix(""))
        subprocess.run(["git", "apply", "--no-index", "--unidiff-zero",
                        source / "tools/integrations/candidate-wrapper.patch"],
                       cwd=root, env=env, check=True)
        if (digest(client) != build["wrapper"] or digest(client.with_suffix("") / "managed.py") != build["managed"]
                or any(digest(pilot / name) != build["files"][name] for name in ("pstack-gatekeeper", "LICENSE"))):
            raise ValueError("Prior client or engine differs from its build receipt")
        (client.with_suffix("") / "input.sha256").write_text(build["input_sha256"])
        binary = cache / "pstack/pstack-gatekeeper" / build["build"] / "no-mistakes"
        binary.parent.mkdir(parents=True)
        shutil.copy2(pilot / "pstack-gatekeeper", binary)
        shutil.copyfile(pilot / "LICENSE", binary.with_name("LICENSE"))
        run("git", "init", "-qb", "main")
        policy = main / ".no-mistakes.yaml"
        policy.write_text("pr:\n  publish_intent: false\n")
        run("git", "add", policy.name)
        run("git", "-c", "user.name=fixture", "-c", "user.email=fixture", "commit", "-qm", "base")
        run("git", "remote", "add", "origin", str(root / "offline.git"))
        run("git", "update-ref", "refs/remotes/origin/main", "HEAD")
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        run("git", "config", "pstack.noMistakesOffer", "false")
        config = main / ".git/config"
        before = config.read_bytes()
        change(client, "activate", main)
        run("git", "worktree", "add", "-qb", "topic", linked)
        old = call(client, "readiness")
        home = Path(old["environment"]["NM_HOME"])
        original = config.read_bytes()
        pending_upgrade(home, call, launcher)
        files = [home / "state.sqlite", home / "config.yaml", home / "no-mistakes", home.parent / "manifest.json",
                 *(Path(old["gate"]) / "hooks" / name for name in ("pre-receive", "post-receive")), policy]

        def snapshot():
            return {str(path): digest(path) for path in files}

        history = snapshot()
        staged = root / "pstack-gatekeeper"
        staged.mkdir(mode=0o700)
        engine = staged / staged.name
        shutil.copy2(package / "libexec" / receipt["build"] / engine.name, engine)
        (staged / "build").write_text(receipt["build"])
        manifest = history[str(home.parent / "manifest.json")]
        marker = home.parent.parent / "registered"

        def reject_stage(reason, fingerprint=manifest):
            routing = config.read_bytes()
            command = [engine, "pstack-stage", "main", old["generation"], fingerprint]
            result = subprocess.run(command, cwd=main, env=env, capture_output=True, text=True)
            if result.returncode != 2 or reason not in result.stderr:
                raise ValueError(f"Expected {reason}, got {result.returncode} and {result.stderr!r}")
            if (set(staged.iterdir()) != {engine, staged / "build"} or config.read_bytes() != routing
                    or snapshot() != history):
                raise ValueError("Rejected staging changed the registration or retained data")

        bare = Path(old["gate"])
        for name in ("pre-receive", "post-receive"):
            hook = bare / "hooks" / name
            mode = stat.S_IMODE(hook.stat().st_mode)
            hook.chmod(mode & ~0o111)
            reject_stage("invalid effective pilot hook: " + name)
            if os.access(hook, os.X_OK):
                raise ValueError("Rejected staging changed the pilot hook permissions")
            hook.chmod(mode)
        settings = bare / "config.worktree"
        saved_settings = settings.read_bytes()
        run("git", "config", "--worktree", "core.hooksPath", root / "unused", cwd=bare)
        changed = settings.read_bytes()
        reject_stage("invalid effective pilot hook: pre-receive")
        if settings.read_bytes() != changed:
            raise ValueError("Rejected staging changed pilot hook routing")
        settings.write_bytes(saved_settings)

        for foreign in ("https://example.invalid/project", "example.invalid:project", str(root / "other.git")):
            run("git", "remote", "set-url", "origin", foreign)
            reject_stage("absolute local pilot origin")
        run("git", "remote", "set-url", "origin", str(root / "offline.git"))
        approval = call(launcher, "upgrade")["digest"]
        alias = root / "state-alias"
        alias.symlink_to(root / "s", target_is_directory=True)
        env["XDG_STATE_HOME"] = str(alias)
        if call(launcher, "upgrade")["digest"] != approval:
            raise ValueError("State directory alias changed the upgrade approval")
        license_path = home / "LICENSE"
        saved = license_path.rename(root / "saved-license")
        for link in (license_path.symlink_to, license_path.hardlink_to):
            link(saved)
            reject_stage("invalid pilot path")
            if not license_path.samefile(saved) or saved.read_bytes() != (pilot / "LICENSE").read_bytes():
                raise ValueError("Rejected staging changed the linked pilot license")
            license_path.unlink()
        saved.rename(license_path)
        reject_stage("pilot receipt changed", "0" * 64)
        marker.rename(root / "saved-marker")
        reject_stage("invalid pilot marker")
        (root / "saved-marker").rename(marker)
        run("git", "remote", "set-url", "no-mistakes", str(root / "foreign.git"))
        reject_stage("pilot routing changed")
        run("git", "remote", "set-url", "no-mistakes", old["gate"])
        run("git", "config", "extensions.worktreeConfig", "true")
        run("git", "config", "--worktree", "remote.origin.pushurl", str(root / "other.git"), cwd=linked)
        reject_stage("pilot origin routing changed")
        run("git", "config", "--worktree", "--unset", "remote.origin.pushurl", cwd=linked)
        run("git", "config", "--worktree", "remote.no-mistakes.pushurl", str(root / "other.git"), cwd=linked)
        reject_stage("pilot routing changed")
        run("git", "config", "--worktree", "--unset", "remote.no-mistakes.pushurl", cwd=linked)
        run("git", "config", "--unset", "extensions.worktreeConfig")
        run("git", "remote", "add", "pstack-gatekeeper", str(root / "disputed.git"))
        reject_stage("gate remote already occupied")
        run("git", "remote", "remove", "pstack-gatekeeper")
        if config.read_bytes() != original:
            raise ValueError("The refusal fixtures changed the pilot's Git settings")
        blob = run("git", "rev-parse", "HEAD:" + policy.name).strip()
        tree = subprocess.check_output(["git", "mktree"], cwd=main, env=env, text=True, timeout=10,
                                       input=f"100644 blob {blob}\t.pstack-gatekeeper.yaml\n").strip()
        incompatible = run("git", "-c", "user.name=fixture", "-c", "user.email=fixture",
                           "commit-tree", tree, "-m", "isolated policy").strip()

        def reject_policy(action):
            routes = config.read_bytes()
            for ref in ("refs/heads/main", "refs/heads/topic", "refs/remotes/origin/main"):
                previous = run("git", "rev-parse", ref).strip()
                run("git", "update-ref", ref, incompatible, previous)
                for checkout in (main, linked):
                    result = subprocess.run([sys.executable, "-IB", launcher, action], cwd=checkout, env=env,
                                            text=True, capture_output=True, timeout=30)
                    if (result.returncode != 2 or "policy" not in json.loads(result.stdout)["reason"]
                            or config.read_bytes() != routes or snapshot() != history
                            or run("git", "rev-parse", ref).strip() != incompatible):
                        raise ValueError(f"Failed to preserve the registration under incompatible policy at {ref}")
                run("git", "update-ref", ref, previous, incompatible)

        reject_policy("upgrade")
        upgraded = change(launcher, "upgrade", linked)
        if upgraded["build"] != receipt["build"] or upgraded["status"] != "managed":
            raise ValueError("Unexpected isolated build")
        gate = Path(run("git", "remote", "get-url", "pstack-gatekeeper").strip())
        engine = gate.parents[1] / "pstack-gatekeeper"
        if digest(engine) != receipt["files"][f'libexec/{receipt["build"]}/pstack-gatekeeper']:
            raise ValueError("The installed engine differs from the package")
        current = Path(__file__).resolve().parents[1] / WRAPPER
        for cwd in (main, linked):
            if (call(launcher, "status", cwd=cwd)["owner"] != "pstack-gatekeeper"
                    or call(client, "readiness", cwd=cwd)["status"] != "conflict"):
                raise ValueError("Ambiguous owner after the upgrade")
            pilot_status = call(current, "readiness", cwd=cwd)
            reason = pilot_status["reason"]
            if (pilot_status["status"] != "conflict" or "--launcher" not in reason
                    or "recover" not in reason or "restore" in reason.lower()):
                raise ValueError("The current pilot must direct recovery to the isolated owner")
            for endpoint in ("push", "pr"):
                plan = subprocess.run([sys.executable, "-IB", current, "plan", "--endpoint", endpoint],
                                      cwd=cwd, env=env, text=True, capture_output=True, timeout=30)
                hold = json.loads(plan.stdout)
                if plan.returncode != 2 or hold["route"] != "hold" or hold["reason"] != reason:
                    raise ValueError("The current pilot must hold publication after the isolated upgrade")
            inventory = run(engine, "axi", "status", "--branch", "main", cwd=cwd)
            if "branch-publication.v1" not in inventory or gate.stem not in inventory:
                raise ValueError("Missing installed branch inventory")
        shutil.rmtree(cache)
        reject_policy("rollback")
        restored = change(launcher, "rollback", main)
        if (restored["generation"] != old["generation"] or config.read_bytes() != original
                or snapshot() != history or call(client, "readiness")["gate"] != old["gate"]):
            raise ValueError("Rollback changed the pilot or its registration")
        for checkout in (main, linked):
            owner = call(client, "readiness", cwd=checkout)
            if owner["status"] != "managed" or owner["gate"] != old["gate"] or owner["generation"] != old["generation"]:
                raise ValueError("The restored pilot does not own every worktree")
        change(client, "deactivate", linked)
        if (config.read_bytes() != before or call(client, "readiness")["status"] != "required"
                or call(launcher, "status")["status"] != "required" or snapshot() != history):
            raise ValueError("Deactivation changed pilot history or lost the team requirement")
        if call(client, "readiness", cwd=main)["status"] != "required" or call(launcher, "status", cwd=main)["status"] != "required":
            raise ValueError("The main checkout lost the team requirement after deactivation")
