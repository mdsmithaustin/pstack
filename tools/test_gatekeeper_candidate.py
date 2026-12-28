from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

from check_gate_upgrade import WRAPPER, verify_profiles, verify_skills

RECIPE = Path(__file__).resolve().parent / "integrations/gate.py"
MEDIA = os.environ.get("PSTACK_GATE_MEDIA", "")


@unittest.skipUnless(MEDIA, "Set PSTACK_GATE_MEDIA to the retained archives")
class GatekeeperCandidate(unittest.TestCase):
    def test_candidate(self):
        """E-1 "Package `pstack-gatekeeper`, its license and build record."
        E-2 "Check the binary can report its identity and branch inventory in a disposable repository."
        E-3 "Remove upstream skill installation and refresh paths from the managed build, including embedded installers."
        E-4 "Retain the existing trial guard for `--skip-user-skill`."
        E-5 "Verify setup, activation and upgrades never write to agent skill directories."
        E-6 "Rehearse activation, upgrade, empty-cache rollback, database and Git configuration restoration, deactivation and refusal to replace a stock gate."
        E-7 "Never rename a live generation in place."
        """
        root = Path(tempfile.mkdtemp(dir="/tmp")).resolve()
        package = root / "package"
        binary = package / "pstack-gatekeeper"
        trial = root / "pstack-nm-trial"
        checkout = root / "project"
        socket = trial / "socket"

        def run(*args):
            return subprocess.check_output(args, cwd=checkout, env=env, text=True)

        def cleanup_trial():
            if os.path.lexists(socket):
                run(binary, "daemon", "stop")
                self.assertFalse(os.path.lexists(socket), "Private daemon socket remained after stop")
            shutil.rmtree(root)

        self.addCleanup(cleanup_trial)
        env = dict(PATH=os.environ["PATH"], HOME=str(root), NO_MISTAKES_TELEMETRY="0")
        media = Path(MEDIA).resolve()
        with tarfile.open(media / "modules.tar.gz") as modules:
            modules.extractall(root / "proxy", filter="data")
        source = media / "no-mistakes.tar.gz"
        inputs = root / "inputs"
        recipe = [sys.executable, "-IB", RECIPE]
        reserved = root / "pstack-nm"
        refusal = subprocess.run([*recipe, "candidate", "--inputs", inputs, "--output", reserved],
                                 capture_output=True, text=True)
        self.assertEqual(refusal.returncode, 2)
        self.assertIn("pstack-nm is reserved for managed gates", refusal.stderr)
        self.assertFalse(os.path.lexists(reserved))
        subprocess.run([*recipe, "collect", "--archive", source, "--proxy", root / "proxy",
                        "--output", inputs], check=True)

        def build(output):
            result = subprocess.check_output([*recipe, "candidate", "--inputs", inputs, "--output", output], text=True)
            self.assertIn("passed legacy upgrade and rollback", result)
            receipt = json.loads((output / "build.json").read_bytes())
            self.assertEqual(receipt["build"], receipt["input_sha256"][:24])
            version = subprocess.check_output([output / "pstack-gatekeeper", "--version"], cwd=root, env=env, text=True)
            self.assertIn(f'PStack Gatekeeper v0.1.0-rc.1 build {receipt["build"]} upstream {receipt["revision"]}', version)
            return receipt

        record = build(package)
        self.assertEqual(build(root / "repeat")["build"], record["build"])
        license_bytes = (package / "LICENSE").read_bytes()
        (inputs / "LICENSE").write_bytes(license_bytes)
        inventory = inputs / "inventory.json"
        manifest = json.loads(inventory.read_bytes())
        manifest["files"]["LICENSE"] = hashlib.sha256(license_bytes).hexdigest()
        inventory.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        self.assertNotEqual(build(root / "changed")["build"], record["build"])
        with tarfile.open(source) as archive:
            license_file = archive.extractfile("no-mistakes-" + record["revision"] + "/LICENSE")
            if license_file is None:
                self.fail("The upstream license must be a file")
            self.assertEqual((package / "LICENSE").read_bytes(), license_file.read())
        for file in (binary, package / "LICENSE"):
            self.assertEqual(record["files"][file.name], hashlib.sha256(file.read_bytes()).hexdigest())
        help_text = subprocess.check_output([binary, "--help"], cwd=root, env=env, text=True)
        self.assertIn("PStack Gatekeeper", help_text)
        self.assertNotIn("skill", help_text)
        symbols = subprocess.check_output(["go", "tool", "nm", binary], text=True,
                                          env=env | {"GOTOOLCHAIN": "local"})
        self.assertNotIn("no-mistakes/internal/skill.", symbols)
        trial.mkdir(mode=0o700)
        env.update(NM_HOME=str(trial), NM_TEST_START_DAEMON="1", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
        checkout.mkdir()
        verify_profiles(binary, root, env, "trial")
        verify_skills(root, seeded=False)
        for args, message in [(("skill", "install"), 'unknown command "skill"'),
                              (("update", "--help"), 'unknown command "update"'),
                              (("init",), "pstack trial requires --skip-user-skill")]:
            result = subprocess.run([binary, *args], cwd=root, env=env, capture_output=True, text=True)
            verify_skills(root, seeded=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)

        run("git", "init", "-q", "-b", "main")
        run("git", "-c", "user.name=fixture", "-c", "user.email=fixture", "commit", "-qm", "base", "--allow-empty")
        run("git", "remote", "add", "origin", root / "offline.git")
        run("git", "update-ref", "refs/remotes/origin/main", "HEAD")
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        sentinel = root / ".agents/skills/no-mistakes/SKILL.md"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_bytes(b"operator edit")
        self.assertIn("Execution is trial-only.", run(binary, "init", "--help"))
        try:
            initialized = run(binary, "init", "--skip-user-skill")
        finally:
            verify_skills(root, seeded=True)
        self.assertTrue(socket.is_socket(), "Private initialization did not start the daemon")
        gate = Path(run("git", "remote", "get-url", "no-mistakes").strip())
        self.assertEqual(gate.parent, trial / "repos")
        for hook in ("pre-receive", "post-receive"):
            self.assertTrue(os.access(gate / "hooks" / hook, os.X_OK))
        status = run(binary, "axi", "status", "--branch", "main")
        self.assertIn("branch-publication.v1", status)
        scope = status.split("\ninventory_complete:", 1)[0]
        self.assertEqual(runpy.run_path(str(WRAPPER))["field"](scope, "  repository_id"), gate.stem)
        for output in (initialized, run(binary, "runs"), run(binary, "axi", "status")):
            self.assertIn("packaged pstack-gatekeeper", output)
            self.assertIn("trial NM_HOME", output)
            self.assertNotIn("wrapper to plan validation", output)


class TrialGuide(unittest.TestCase):
    def test_launch_prerequisites(self):
        """#708. The example tried to validate the default branch of a fresh checkout."""
        guide = RECIPE.with_suffix(".md").read_text(encoding="utf-8")
        trial = guide.split("For a new private trial", 1)[1].split("### Use a returned command", 1)[0]
        launch = 'NM_HOME="$home" "$binary" axi run --intent-file "$intent_file" --skip push,pr,ci'
        setup, example = trial.split("Start a private validation directly with\n", 1)
        self.assertEqual(example.splitlines()[0], f"`{launch}`.")
        self.assertNotIn('axi run --intent-file "$intent_file" --skip push,pr,ci', setup)
        for command in ("git switch -c ", "git commit ", "git status --short"):
            self.assertIn(command, setup)
        self.assertLess(setup.index("git switch -c "), setup.index("git commit "))
        self.assertLess(setup.index("git commit "), setup.index("git status --short"))
        self.assertIn('intent_file="$trial/intent.txt"', setup)
        self.assertIn("outside the checkout", setup)

        reviewed = r"""binary="$work/candidate/pstack-gatekeeper"
git switch -c gatekeeper-trial || exit 1
(set -C && printf '%s\n' 'Gatekeeper trial' > gatekeeper-trial.txt) || exit 1
git add -- gatekeeper-trial.txt || exit 1
git commit -m 'Add a Gatekeeper trial note' || exit 1
trial=$(mktemp -d /tmp/gate.XXXXXXXX) || exit 1
intent_file="$trial/intent.txt"
printf '%s\n' 'Add a Gatekeeper trial note' > "$intent_file" || exit 1
home=$(cd "$trial" && pwd -P) || exit 1
home="$home/pstack-nm-trial"
mkdir -m 700 "$home" || exit 1
"""
        self.assertEqual(setup.split("```sh\n", 1)[1].split("\n```", 1)[0],
                         reviewed + 'NM_HOME="$home" "$binary" init --skip-user-skill && git status --short')
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory).resolve()
            checkout = root / "clone"
            env = dict(PATH=os.environ["PATH"], HOME=str(root), work=str(root),
                       GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file",
                       GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@example.org",
                       GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@example.org")

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, env=env, text=True).strip()

            git("init", "-q", "-b", "main", "origin")
            git("-C", "origin", "commit", "-qm", "base", "--allow-empty")
            git("clone", "-q", "origin", "clone")
            self.assertEqual(git("-C", "clone", "branch", "--show-current"), "main")
            binary = root / "candidate/pstack-gatekeeper"
            binary.parent.mkdir()
            binary.write_text('#!/bin/sh\nprintf "%s\\000" "$0" "$NM_HOME" "$@" > "$HOME/launch"\n', encoding="utf-8")
            binary.chmod(0o700)
            env["NM_HOME"] = str(root / "ambient")
            script = reviewed.replace("/tmp/gate.", '"$HOME"/gate.')
            script += launch + ' || exit 1\ntest "$NM_HOME" = "$HOME/ambient"'
            subprocess.run(["sh", "-c", script], cwd=checkout, env=env, check=True, capture_output=True)
            self.assertEqual(git("-C", "clone", "branch", "--show-current"), "gatekeeper-trial")
            self.assertEqual(git("-C", "clone", "rev-parse", "HEAD^"), git("-C", "clone", "rev-parse", "origin/main"))
            self.assertEqual(git("-C", "clone", "show", "HEAD:gatekeeper-trial.txt"), "Gatekeeper trial")
            self.assertEqual(git("-C", "clone", "status", "--short"), "")
            intent, = root.glob("gate.*/intent.txt")
            self.assertFalse(intent.resolve().is_relative_to(checkout))
            self.assertTrue(intent.read_text(encoding="utf-8").strip())
            self.assertEqual((root / "launch").read_bytes().decode().split("\0"), [
                str(binary), str(intent.parent / "pstack-nm-trial"), "axi", "run",
                "--intent-file", str(intent), "--skip", "push,pr,ci", "",
            ])


class PolicyFixture:
    def __enter__(self):
        self.root = Path(tempfile.mkdtemp(dir="/tmp")).resolve()
        self.home = self.root / "pstack-gatekeeper-trial"
        self.stop_failed = False
        return self

    def stop(self, run, binary):
        try:
            run(binary, "daemon", "stop", "--force")
            if os.path.lexists(self.home / "socket"):
                raise AssertionError("Private daemon socket remained after stop")
        except BaseException:
            self.stop_failed = True
            raise

    def __exit__(self, exc_type, error, traceback):
        if self.stop_failed or os.path.lexists(self.home / "socket"):
            note = f"Retained daemon fixture at {self.root}"
            if error is None:
                raise AssertionError(note)
            error.add_note(note)
        else:
            shutil.rmtree(self.root)


class PolicyFixtureCleanup(unittest.TestCase):
    def test_successful_stop_removes_fixture(self):
        with PolicyFixture() as trial:
            trial.home.mkdir()
            socket = trial.home / "socket"
            socket.touch()
            trial.stop(lambda *args: socket.unlink(), "gatekeeper")
        self.assertFalse(trial.root.exists())

    def test_failure_before_start_removes_fixture(self):
        with self.assertRaises(RuntimeError):
            with PolicyFixture() as trial:
                raise RuntimeError("inspection failed")
        self.assertFalse(trial.root.exists())

    def test_failed_stop_retains_fixture(self):
        def failed_stop(*args):
            raise subprocess.CalledProcessError(17, args)

        for run, expected in ((failed_stop, subprocess.CalledProcessError), (lambda *args: None, AssertionError)):
            with self.subTest(expected=expected):
                with self.assertRaises(expected) as caught:
                    with PolicyFixture() as trial:
                        trial.home.mkdir()
                        (trial.home / "state.sqlite").touch()
                        if expected is AssertionError:
                            (trial.home / "socket").touch()
                        trial.stop(run, "gatekeeper")
                self.assertTrue((trial.home / "state.sqlite").exists())
                self.addCleanup(shutil.rmtree, trial.root)
                self.assertIn(str(trial.root), str(caught.exception.__notes__))


def record_mise(root):
    folder = root / "recorders"
    folder.mkdir()
    mise = folder / "mise"
    calls = folder / "mise.calls"
    calls.write_bytes(b"")
    mise.write_text('#!/bin/sh\necho "$@" >> "$0.calls"\nexit 1\n')
    mise.chmod(0o755)
    return str(folder) + os.pathsep + os.environ["PATH"], calls


@unittest.skipUnless(MEDIA, "Set PSTACK_GATE_MEDIA to the retained archives")
class GatekeeperPolicy(unittest.TestCase):
    def test_inspection_and_launch(self):
        """
        G4-1 "Keep the local preview offline."
        G4-2 "Missing cached facts show as unknown."
        G4-3 "Invalid or contradictory requirements hold publication."
        G4-4 "If only the other engine's requirement exists, preserve it."
        G4-5 "Only approved local registration selects an owner."
        G4-6 "If both files exist, flag contradictory requirements and hold publication until resolved."
        G4-7 "New settings on a feature branch cannot authorize their own use."
        G4-8 "Revalidate the trusted default branch when a run starts."
        G4-10 "Either can prohibit publication."
        G4-11 "PStack also omits the instructions for the run."
        G4-12 "Keep both local options off."
        G4-13 "Show effective overrides and destinations before publication."
        G4-14 "The trusted team value takes precedence over a local repository preference, then the local default."
        G4-15 "Preserve existing protections."
        G4-17 "Discovery must never execute a candidate command."
        G4-18 "Both start off in a clean installation."
        G4-19 "Omit both from the starter file and show inherited values."
        G4-20 "Each option reports its value, source and scope."
        G4-21 "Existing policy takes precedence over suggestions."
        RG4-1 "Give setup and the engine one policy resolver."
        RG4-2 "Separate gate requirements, selected owner, effective settings and proposed edits."
        RG4-6 "An unknown value must include the reason."
        RG4-8 "Observe only approved inputs or an explicit hold."
        RG4-9 "New settings on a feature branch cannot authorize their own use."
        RG4-11 "Once the team adopts `.pstack-gatekeeper.yaml`, PStack requires a gate even in clones that have no registration."
        RG4-13 "Key selection by the resolved Git common directory."
        RG4-14 "Separate clones of the same origin choose independently."
        RG4-15 "If ownership is unclear, stop publication."
        RG4-18 "Use only the selected engine's settings."
        RG4-20 "Never silently merge or synchronize policies."
        RG4-22 "Require that engine or a team-approved equivalent before publication."
        RG4-23 "A draft has no effect until accepted at the appropriate scope."
        RG4-25 "Set both to false when creating their respective configurations."
        RG4-26 "Retain per-run omission."
        RG4-27 "Setting one value to `true` cannot override another restriction."
        RG4-28 "Set both to false locally."
        RG4-30 "This can happen even with branch storage off."
        RG4-31 "Suggest `minimal` in the team draft."
        RG4-32 "Preview `collapsed` and `full`."
        RG4-33 "This is the fallback when no preference applies."
        RG4-35 "Include the policy itself."
        RG4-36 "Suggest `.github/workflows/**` and `.github/rulesets/**` on GitHub."
        RG4-50 "To require a setting to be off for everyone, set it to `false` in the team file."
        RG4-51 "This choice cannot trigger a rebase by itself."
        """
        with PolicyFixture() as trial:
            root = trial.root
            media = Path(MEDIA).resolve()
            with tarfile.open(media / "modules.tar.gz") as modules:
                modules.extractall(root / "proxy", filter="data")
            inputs = root / "inputs"
            subprocess.run([sys.executable, "-IB", RECIPE, "collect", "--archive", media / "no-mistakes.tar.gz",
                            "--proxy", root / "proxy", "--output", inputs], check=True)
            digest = hashlib.sha256((inputs / "inventory.json").read_bytes()).hexdigest()
            package = root / "package"
            subprocess.run([sys.executable, "-IB", RECIPE.parent / "gatekeeper/package-gatekeeper.py",
                            "--isolated", "--inputs", inputs, "--inventory-sha256", digest,
                            "--output", package], check=True)
            self.inspect_package(trial, package)
            self.check_activation(package)

    def check_cached_inspection(self, run, linked, launcher):
        """G4 performance budget for cached policy in a linked worktree."""
        readiness, show = [], []
        commands = ((readiness, "off", (sys.executable, "-B", WRAPPER.resolve(), "readiness")),
                    (show, "required", (launcher, "config", "show")))
        for pair in range(6):
            for samples, expected, command in commands:
                start = time.perf_counter()
                output = run(*command, cwd=linked)
                elapsed = (time.perf_counter() - start) * 1000
                self.assertEqual(json.loads(output)["status"], expected)
                if pair:
                    samples.append(elapsed)
        baseline, candidate = statistics.median(readiness), statistics.median(show)
        limit = max(baseline * 1.2, baseline + 100)
        print("Cached inspection (ms): readiness", baseline, "show", candidate, "limit", limit)
        self.assertLessEqual(candidate, limit)

    def inspect_package(self, trial, package):
        root = trial.root
        launcher = package / "bin/pstack-gatekeeper"
        build = json.loads((package / "receipt.json").read_bytes())["build"]
        binary = package / "libexec" / build / launcher.name
        home = trial.home
        home.mkdir(mode=0o700)
        env = dict(HOME=str(root), PATH=os.environ["PATH"], GIT_ALLOW_PROTOCOL="file",
                   PSTACK_GATEKEEPER_TELEMETRY="0", PSTACK_GATEKEEPER_HOME=str(home),
                   PSTACK_GATEKEEPER_TEST_START_DAEMON="1", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="fixture", GIT_COMMITTER_NAME="fixture",
                   GIT_AUTHOR_EMAIL="fixture@example.org", GIT_COMMITTER_EMAIL="fixture@example.org")
        origin, checkout, linked = root / "origin", root / "clone", root / "linked"

        def run(*args, cwd=checkout):
            return subprocess.check_output(args, cwd=cwd, text=True, env=env, timeout=45).strip()

        def preview(*args, cwd=linked):
            return json.loads(run(launcher, "config", *(args or ("show",)), cwd=cwd))

        def assert_unregistered(state):
            for command in (("config", "show"), ("config", "explain", "ci.rebase_behind"), ("status",), ("recover",)):
                info = json.loads(run(launcher, *command, cwd=linked))
                self.assertEqual(info["status"], state, command)
                self.assertIsNone(info["owner"], command)
                if command == ("recover",) and state == "required":
                    self.assertIn("Stop publication", info["next"])

        def unresolved_ci():
            for name in ("ci.rebase_behind", "ci.carry_review_on_replay"):
                explanation = preview("explain", name)
                self.assertEqual(explanation["effective"][name]["value"], "unknown")
                self.assertIn("Restore the cached default branch", explanation["change"])
                self.assertIn("correct its policy", explanation["change"])

        run("git", "init", "-q", "-b", "main", origin, cwd=root)
        team, upstream = ".pstack-gatekeeper.yaml", ".no-mistakes.yaml"

        def commit(folder, body):
            (folder / team).write_text(body)
            run("git", "add", "-A", cwd=folder)
            run("git", "commit", "-qm", "policy", cwd=folder)

        commit(origin, "{}")
        run("git", "clone", "-q", origin, checkout, cwd=root)
        run("git", "worktree", "add", "-q", "-b", "feature", linked)
        before = (checkout / ".git/config").read_bytes()
        fresh = preview()
        self.assertEqual(fresh["status"], "required")
        self.assertIsNone(fresh["owner"])
        self.assertEqual(fresh["requirements"], [team])
        self.check_cached_inspection(run, linked, launcher)
        assert_unregistered("required")
        self.assertTrue(fresh["holds"])
        self.assertEqual(fresh["effective"]["pr.appendix"]["value"], "full")
        self.assertEqual(fresh["proposed"]["team"], {"pr.appendix": "minimal", "pr.publish_intent": False,
                                                     "protected_paths": [team]})
        self.assertEqual(fresh["proposed"]["local"], {"intent.publish_intent": False,
            "test.evidence.store_in_repo": False, "test.evidence.attach_media": False})
        for key in ("test.evidence.store_in_repo", "test.evidence.attach_media",
                    "ci.rebase_behind", "ci.carry_review_on_replay"):
            self.assertIs(fresh["effective"][key]["value"], False)
        self.assertEqual(fresh["effective"]["commands.lint"]["value"], "")
        self.assertIn("pstack-gatekeeper/evidence", fresh["effective"]["test.evidence.store_in_repo"]["destination"])
        self.assertEqual((checkout / ".git/config").read_bytes(), before)
        self.assertFalse(list(home.iterdir()))
        run("git", "remote", "add", "no-mistakes", root / "unknown")
        disputed = preview()
        self.assertEqual(disputed["status"], "conflict")
        assert_unregistered("conflict")
        self.assertTrue(disputed["holds"])
        self.assertIsNone(disputed["owner"])
        self.assertEqual(disputed["requirements"], [team])
        self.assertEqual(disputed["default_commit"], run("git", "rev-parse", "origin/main"))
        self.assertEqual(disputed["effective"]["pr.appendix"]["value"], "full")
        run("git", "remote", "remove", "no-mistakes")
        hosted = "https://github.com/example/project.git"
        github_paths = [team, ".github/workflows/**", ".github/rulesets/**"]
        for remote, paths in (("github.com/example/project", [team]),
                              ("https://gitlab.com/example/project.git", [team]),
                              ("git@github.com:example/project.git", github_paths),
                              ("ssh://git@github.com/example/project.git", github_paths),
                              (hosted, github_paths)):
            run("git", "remote", "set-url", "origin", remote)
            for result in (preview(), preview("explain", "protected_paths")):
                self.assertEqual(result["proposed"]["team"]["protected_paths"], paths)
                self.assertNotIn("github", result)
        local = home / "config.yaml"
        default_appendix = "pr: {appendix: full}\n"
        local.write_text(default_appendix + "repository_overrides:\n"
                         "  https://github.com/example/project:\n    pr: {appendix: minimal}\n")

        def appendix(value, source, scope):
            for result in (preview(), preview("explain", "pr.appendix")):
                self.assertEqual(result["effective"]["pr.appendix"],
                                 {"value": value, "source": source, "scope": scope})

        appendix("minimal", "config.yaml repository_overrides", "local repository")
        for body, expected in (("pr: {appendix: collapsed}", ("collapsed", team, "team")),
                               ("{}", ("minimal", "config.yaml repository_overrides", "local repository"))):
            commit(origin, body)
            run("git", "fetch", "-q", origin, "main:refs/remotes/origin/main")
            appendix(*expected)
        local.write_text(default_appendix)
        appendix("full", "config.yaml", "local")
        run("git", "symbolic-ref", "-d", "refs/remotes/origin/HEAD")
        local.write_text("test: {evidence: {store_in_repo: true, attach_media: true}}\n")
        unknown = preview()
        unresolved_ci()
        storage = unknown["effective"]["test.evidence.store_in_repo"]
        self.assertIs(storage["value"], True)
        self.assertEqual(storage["source"], "config.yaml")
        self.assertEqual(storage["destination"], "unknown")
        self.assertIn("default branch", storage["destination_reason"])
        self.assertIn("attachments", unknown["effective"]["test.evidence.attach_media"]["destination"])
        self.assertNotIn(hosted, json.dumps(unknown))
        self.assertEqual(unknown["effective"]["pr.template"]["value"], "unknown")
        self.assertIn("default branch", unknown["effective"]["pr.template"]["source"])
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

        def unresolved_destination(name, reason, *, state=None):
            for result in (preview(), preview("explain", name)):
                if state:
                    self.assertEqual(result["status"], state)
                    self.assertIsNone(result["owner"])
                    self.assertTrue(result["holds"])
                    self.assertTrue(any("publication routing" in hold for hold in result["holds"]))
                    self.assertNotIn(hosted, json.dumps(result))
                    self.assertNotIn(divergent, json.dumps(result))
                option = result["effective"][name]
                self.assertIs(option["value"], True)
                self.assertEqual(option["source"], "config.yaml")
                self.assertEqual(option["scope"], "local")
                self.assertEqual(option["destination"], "unknown")
                self.assertIn(reason, option["destination_reason"])

        divergent = "https://example.invalid/other/destination.git"

        def divergent_origin(folder, state, setting="pushurl"):
            run("git", "config", "--add", "remote.origin." + setting, divergent, cwd=folder)
            for name in ("test.evidence.store_in_repo", "test.evidence.attach_media"):
                unresolved_destination(name, "publication routing", state=state)
            if state == "conflict":
                for command in ("status", "recover"):
                    self.assertEqual(json.loads(run(launcher, command, cwd=linked))["status"], "conflict")
            else:
                self.assertEqual(preview()["effective"]["pr.appendix"]["value"], "minimal")
            run("git", "config", "--fixed-value", "--unset", "remote.origin." + setting, divergent, cwd=folder)

        local.write_text(local.read_text() + "repository_overrides:\n"
                         "  https://github.com/example/project:\n    pr: {appendix: minimal}\n")
        divergent_origin(checkout, "required")
        divergent_origin(checkout, "required", "url")
        run("git", "remote", "set-url", "origin", "ssh://git@example.invalid/team/project.git")
        unresolved_destination("test.evidence.attach_media", "attachment service")
        run("git", "remote", "set-url", "origin", origin)
        unresolved_destination("test.evidence.attach_media", "attachment service")
        self.assertIn("pstack-gatekeeper/evidence", preview()["effective"]["test.evidence.store_in_repo"]["destination"])
        run("git", "remote", "rename", "origin", "offline")
        for name in ("test.evidence.attach_media", "test.evidence.store_in_repo"):
            unresolved_destination(name, "origin is unavailable")
        run("git", "remote", "rename", "offline", "origin")

        def refresh(body):
            commit(origin, body)
            run("git", "fetch", "-q", "origin")
            return preview()

        (linked / upstream).write_text("{}")
        run("git", "add", upstream, cwd=linked)
        run("git", "commit", "-qm", "require upstream", cwd=linked)

        def assert_conflict(result, reason):
            self.assertEqual(set(result["requirements"]), {team, upstream})
            self.assertIn(reason, result["holds"])
            self.assertTrue(any("conflicting gate requirements" in hold for hold in result["holds"]))

        assert_conflict(refresh("pr: {appendix: invalid}"), "invalid team policy")
        unresolved_ci()
        (origin / team).unlink()
        (origin / team).symlink_to("missing")
        run("git", "add", team, cwd=origin)
        run("git", "commit", "-qm", "invalid policy type", cwd=origin)
        run("git", "fetch", "-q", "origin")
        assert_conflict(preview("explain", "pr.template"), "invalid team policy file")
        (origin / team).unlink()
        missing = "1" * len(run("git", "rev-parse", "HEAD"))
        tree = subprocess.check_output(["git", "mktree", "--missing"], cwd=linked, env=env, text=True,
                                       input=f"100644 blob {missing}\t{team}\n").strip()
        for rev, reason in ((tree, "unreadable team policy"), (missing, "unknown trusted policy tree")):
            result = json.loads(subprocess.check_output(
                [binary, "pstack-policy", rev, "HEAD", ""], cwd=linked, env=env, input="", text=True))
            assert_conflict(result, reason)
        run("git", "switch", "-q", "--detach", "origin/main", cwd=linked)
        (origin / upstream).write_text("commands: {lint: upstream}")
        conflict = refresh("commands: {lint: trusted}")
        self.assertEqual(set(conflict["requirements"]), {team, upstream})
        self.assertIn("conflicting", conflict["holds"][0])
        self.assertEqual(conflict["effective"]["commands.lint"]["value"], "trusted")
        run("git", "remote", "add", "pstack-gatekeeper", root / "unknown")
        disputed = preview("explain", "commands.lint")
        self.assertEqual(disputed["status"], "conflict")
        assert_unregistered("conflict")
        self.assertIsNone(disputed["owner"])
        self.assertEqual(set(disputed["requirements"]), {team, upstream})
        self.assertEqual(disputed["effective"]["commands.lint"]["value"], "trusted")
        self.assertGreaterEqual(len(disputed["holds"]), 2)
        run("git", "remote", "remove", "pstack-gatekeeper")
        (origin / team).unlink()
        run("git", "commit", "-qam", "upstream only", cwd=origin)
        run("git", "fetch", "-q", "origin")
        run("git", "switch", "-q", "--detach", "origin/main", cwd=linked)
        self.assertEqual(preview()["requirements"], [upstream])
        self.assertIn("upstream gate", preview()["holds"][0])
        assert_unregistered("required")
        env["SANDBOX_NAME"] = "fixture"
        assert_unregistered("host")
        del env["SANDBOX_NAME"]
        run("git", "rm", "-q", upstream, cwd=linked)
        run("git", "commit", "-qm", "drop feature requirement", cwd=linked)
        assert_unregistered("required")
        run("git", "symbolic-ref", "-d", "refs/remotes/origin/HEAD")
        assert_unregistered("off")

        empty = run("git", "rev-parse", "HEAD", cwd=linked)
        run("git", "update-ref", "refs/remotes/origin/inspection", empty)
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/inspection")
        self.assertFalse(preview()["holds"])

        def routing_hold():
            shown = preview()
            for result in (shown, preview("explain", "ci.rebase_behind")):
                self.assertEqual(result["status"], "off")
                self.assertIsNone(result["owner"])
                self.assertEqual(result["requirements"], [])
                self.assertEqual(result["default_commit"], empty)
                self.assertTrue(any("publication routing" in hold for hold in result["holds"]))
                self.assertNotIn(divergent, json.dumps(result))
            for name in ("test.evidence.store_in_repo", "test.evidence.attach_media"):
                self.assertEqual(shown["effective"][name]["destination"], "unknown")

        run("git", "config", "--add", "remote.origin.pushurl", divergent)
        routing_hold()
        run("git", "config", "--unset", "remote.origin.pushurl")
        self.assertFalse(preview()["holds"])
        run("git", "config", "remote.origin.url", "")
        routing_hold()
        run("git", "config", "--unset", "remote.origin.url")
        routing_hold()
        run("git", "config", "remote.origin.url", origin)
        self.assertFalse(preview()["holds"])
        broken = subprocess.check_output(
            ["git", "hash-object", "-w", "-t", "commit", "--stdin"], cwd=linked, env=env, text=True,
            input=f"tree {missing}\nauthor fixture <fixture@example.org> 1 +0000\n"
                  "committer fixture <fixture@example.org> 1 +0000\n\nmissing tree\n").strip()

        def unreadable_trees(state):
            original = run("git", "rev-parse", "HEAD", cwd=linked)
            cached = "refs/remotes/origin/inspection"
            run("git", "symbolic-ref", "refs/remotes/origin/HEAD", cached)
            for trusted_rev, head_rev, reason in ((broken, empty, "unknown trusted policy tree"),
                                                   (empty, broken, "unknown HEAD policy tree"),
                                                   (None, broken, "unknown HEAD policy tree")):
                if trusted_rev:
                    run("git", "update-ref", cached, trusted_rev)
                else:
                    run("git", "symbolic-ref", "-d", "refs/remotes/origin/HEAD")
                run("git", "update-ref", "--no-deref", "HEAD", head_rev, cwd=linked)
                for result in (preview(), preview("explain", "pr.template")):
                    self.assertEqual(result["status"], state)
                    self.assertEqual(result["requirements"], [])
                    self.assertIn(reason, result["holds"])
                for command in ("status", "recover"):
                    held = subprocess.run([launcher, command], cwd=linked, env=env, text=True,
                                          capture_output=True, timeout=45)
                    self.assertEqual(held.returncode, 2, held.stdout)
                    response = json.loads(held.stdout)
                    self.assertEqual(response["route"], "hold")
                    self.assertIn(reason, response["reason"])
            run("git", "update-ref", "--no-deref", "HEAD", original, cwd=linked)
            run("git", "update-ref", "-d", cached)

        unreadable_trees("off")
        run("git", "switch", "-q", "--detach", "origin/main", cwd=linked)
        assert_unregistered("required")
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        (origin / upstream).unlink()
        (origin / "template.md").write_text("# approved")
        local.write_text("pr: {appendix: full}\nintent: {publish_intent: false}\n"
                         "test: {evidence: {store_in_repo: false, attach_media: true}}\n"
                         "ci: {rebase_behind: true, carry_review_on_replay: true}\n")
        refresh("pr: {appendix: collapsed, template: template.md, publish_intent: true}\n"
                "protected_paths: ['infra/**']\ncommands: {lint: 'touch sentinel'}\n"
                "test: {evidence: {branch: pstack-gatekeeper/evidence-team}}\n"
                "ci: {carry_review_on_replay: false}\n")
        run("git", "switch", "-q", "-c", "proposal", "origin/main", cwd=linked)
        commit(linked, "commands: {lint: feature}\npr: {template: feature.md}\nprotected_paths: []\n")
        run("git", "remote", "set-url", "origin", hosted)
        result = preview()
        options = result["effective"]
        for name, option in options.items():
            self.assertTrue(option["source"] and option["scope"], name)
            self.assertIn("value", option)
        self.assertEqual(options["commands.lint"]["value"], "touch sentinel")
        self.assertFalse((linked / "sentinel").exists())
        self.assertEqual(options["pr.template"]["value"], "template.md")
        self.assertEqual(options["pr.appendix"]["value"], "collapsed")
        self.assertIs(options["pr.publish_intent"]["value"], True)
        self.assertFalse(options["publish_intent"]["value"])
        self.assertEqual(options["protected_paths"]["value"], ["infra/**"])
        self.assertIn("infra/**", result["proposed"]["team"]["protected_paths"])
        self.assertTrue(options["test.evidence.attach_media"]["value"])
        self.assertFalse(options["test.evidence.store_in_repo"]["value"])
        self.assertIn("attachments", options["test.evidence.attach_media"]["destination"])
        self.assertIn("pstack-gatekeeper/evidence-team", options["test.evidence.store_in_repo"]["destination"])
        self.assertEqual(options["ci.carry_review_on_replay"], {"value": False, "scope": "team", "source": team})
        key = "ci.rebase_behind"
        self.assertIn("config.yaml", preview("explain", key)["change"])
        self.assertEqual(preview("explain", key)["effective"],
                         {key: {"value": True, "scope": "local", "source": "config.yaml"}})
        local.write_text("ci: [")
        malformed = preview()
        self.assertIn("invalid local config.yaml", malformed["holds"])
        self.assertEqual(malformed["proposed"], result["proposed"])
        for name in ("publish_intent", "pr.publish_intent", "pr.appendix", "pr.template", "protected_paths",
                     "commands.lint", "ci.carry_review_on_replay"):
            self.assertEqual(malformed["effective"][name], options[name])
        for name in ("intent.publish_intent", "test.evidence.store_in_repo", "test.evidence.attach_media", key):
            option = malformed["effective"][name]
            self.assertEqual(option["value"], "unknown")
            self.assertEqual(option["source"], "invalid local config.yaml")
            self.assertEqual(option["scope"], "local")
            self.assertEqual(option.get("destination"), options[name].get("destination"))
        self.assertIn("config.yaml", preview("explain", key)["change"])
        carry = preview("explain", "ci.carry_review_on_replay")
        self.assertIn("default branch", carry["change"])
        self.assertEqual(carry["effective"]["ci.carry_review_on_replay"], options["ci.carry_review_on_replay"])
        run("git", "symbolic-ref", "-d", "refs/remotes/origin/HEAD")
        both = preview()["effective"]
        unresolved_ci()
        self.assertEqual(both["publish_intent"], options["publish_intent"])
        storage = both["test.evidence.store_in_repo"]
        self.assertEqual(storage["source"], "invalid local config.yaml")
        self.assertEqual(storage["destination"], "unknown")
        self.assertIn("default branch", storage["destination_reason"])
        self.assertIn("default branch", both[key]["source"])
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        run("git", "remote", "set-url", "origin", origin)
        local.write_text("intent: {publish_intent: true}\nci: {carry_review_on_replay: true}\n")
        self.assertFalse(preview()["effective"]["publish_intent"]["value"])
        settings = refresh("pr: {publish_intent: false, appendix: full}\n")["effective"]
        self.assertFalse(settings["publish_intent"]["value"])
        self.assertFalse(settings["ci.rebase_behind"]["value"])
        self.assertTrue(settings["ci.carry_review_on_replay"]["value"])
        self.assertEqual(settings["pr.appendix"]["scope"], "team")
        self.assertEqual(settings["pr.appendix"]["value"], "full")
        self.assertEqual(run("git", "status", "--porcelain", cwd=linked), "")
        fake = root / "agent"
        fake.write_text('#!/bin/sh\ntouch "$HOME/agent-ran"\nexit 1\n')
        fake.chmod(0o700)
        local.write_text(f"agent: claude\nagent_path_override:\n  claude: {fake}\n")
        try:
            run(binary, "init", "--skip-user-skill")
            self.assertEqual(preview()["status"], "trial")
            self.assertEqual(preview(cwd=checkout)["status"], "trial")
            run("git", "switch", "-q", "--detach", cwd=linked)
            unreadable_trees("trial")
            run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
            run("git", "switch", "-q", "proposal", cwd=linked)
            original_config = local.read_text()
            local.write_text(original_config + "test: {evidence: {store_in_repo: true, attach_media: true}}\n")
            gate = Path(run("git", "remote", "get-url", "pstack-gatekeeper"))
            for folder in (checkout, gate):
                divergent_origin(folder, "conflict")

            def disputed_destinations():
                for name in ("test.evidence.store_in_repo", "test.evidence.attach_media"):
                    unresolved_destination(name, "publication routing", state="conflict")
                for command in ("status", "recover"):
                    self.assertEqual(json.loads(run(launcher, command, cwd=linked))["status"], "conflict")

            def healthy_trial():
                for command in ("status", "recover"):
                    self.assertEqual(json.loads(run(launcher, command, cwd=linked))["status"], "trial")
                self.assertEqual(preview()["status"], "trial")
                for key in ("test.evidence.store_in_repo", "test.evidence.attach_media"):
                    self.assertEqual(preview("explain", key)["status"], "trial")

            def missing_hook(name):
                hook = gate / "hooks" / name
                saved = hook.rename(root / name)
                try:
                    disputed_destinations()
                finally:
                    saved.rename(hook)

            run("git", "remote", "add", "no-mistakes", root / "unknown")
            disputed_destinations()
            run("git", "remote", "remove", "no-mistakes")
            hooks = ("pre-receive", "post-receive")
            healthy_trial()
            for name in hooks:
                missing_hook(name)
                healthy_trial()
            run("git", "remote", "set-url", "origin", hosted)
            for name in hooks:
                missing_hook(name)
            run("git", "remote", "set-url", "origin", hosted, cwd=gate)
            disputed_destinations()
            running = os.path.lexists(home / "socket")
            if running:
                trial.stop(run, binary)
            run("git", "remote", "remove", "pstack-gatekeeper")
            try:
                disputed_destinations()
                self.assertEqual(preview(cwd=checkout)["status"], "conflict")
                for path in (home / "state.sqlite", gate):
                    saved = path.rename(root / path.name)
                    try:
                        disputed_destinations()
                        self.assertFalse(os.path.lexists(path))
                    finally:
                        saved.rename(path)
            finally:
                run("git", "remote", "add", "pstack-gatekeeper", gate)
            for folder in (checkout, gate):
                run("git", "remote", "set-url", "origin", origin, cwd=folder)
            restored = preview()["effective"]
            self.assertIn("pstack-gatekeeper/evidence", restored["test.evidence.store_in_repo"]["destination"])
            self.assertIn("attachment service", restored["test.evidence.attach_media"]["destination_reason"])
            local.write_text(original_config)
            if running:
                run(binary, "daemon", "start")
            healthy_trial()
            other = root / "other"
            run("git", "clone", "-q", origin, other)
            for command in (("config", "show"), ("config", "explain", "ci.rebase_behind"), ("status",), ("recover",)):
                self.assertEqual(json.loads(run(launcher, *command, cwd=other))["status"], "required")

            skip_publication = ("-o", "pstack-gatekeeper.skip=push,pr,ci")

            def refused(branch, reason, *options):
                attempt = subprocess.run(["git", "push", *options, "-o", "pstack-gatekeeper.intent=Rml4dHVyZQ==",
                                          "pstack-gatekeeper", f"HEAD:refs/heads/{branch}"], cwd=linked,
                                         env=env, capture_output=True, text=True, timeout=45)
                self.assertEqual(attempt.returncode, 0, attempt.stderr)
                self.assertIn("notify-push failed", attempt.stderr)
                self.assertIn(reason, attempt.stderr)
                self.assertNotIn("Pipeline started", attempt.stderr)
                self.assertFalse((root / "agent-ran").exists())
                self.assertEqual(run("git", "show-ref", cwd=origin), refs)

            trusted = preview()
            self.assertEqual(trusted["status"], "trial")
            self.assertEqual(trusted["default_commit"], run("git", "rev-parse", "HEAD", cwd=origin))
            self.assertEqual(trusted["effective"]["pr.appendix"]["value"], "full")
            commit(origin, "pr: {appendix: invalid}\n")
            refs = run("git", "show-ref", cwd=origin)
            self.assertNotEqual(run("git", "rev-parse", "HEAD", cwd=origin), trusted["default_commit"])
            self.assertEqual(run("git", "rev-parse", "origin/main"), trusted["default_commit"])
            refused("proposal", "unparseable")
            self.assertFalse((linked / "sentinel").exists())

            private_config = (f"agent: claude\nagent_path_override:\n  claude: {fake}\n"
                              "intent: {publish_intent: true}\n")
            local.write_text(private_config)
            (origin / upstream).write_text("{}")
            validation = root / "validation"
            allowed = ("pr: {publish_intent: true}\ncommands:\n"
                       f"  test: 'test -s fixture.txt && echo test >> {validation}'\n"
                       f"  lint: 'test -s fixture.txt && echo lint >> {validation}'\n")
            refresh(allowed)
            run("git", "switch", "-q", "-c", "private", "origin/main", cwd=linked)
            (linked / "fixture.txt").write_text("private validation")
            commit(linked, allowed)
            options = preview()["effective"]
            self.assertIs(options["intent.publish_intent"]["value"], True)
            self.assertIs(options["pr.publish_intent"]["value"], True)
            refs = run("git", "show-ref", cwd=origin)
            refused("publication", "conflicting gate requirements")
            local.write_text(private_config + "test: {evidence: {store_in_repo: true}}\n")
            refused("evidence", "conflicting gate requirements", *skip_publication)
            local.write_text(private_config)
            fake.write_text("""#!/bin/sh
cat >/dev/null
echo '{"type":"result","subtype":"success","result":"ok","structured_output":{"findings":[{"id":"F1","severity":"warning","file":"fixture.txt","line":1,"description":"Confirm fixture wording","action":"ask-user"}],"summary":"Review fixture","reviewed_paths":["fixture.txt"],"risk_level":"low","risk_rationale":"fixture","risk_scope":"source-or-external"}}'
""")
            private = subprocess.run(["git", "push", *skip_publication,
                                      "-o", "pstack-gatekeeper.intent=UHJpdmF0ZSBmaXh0dXJl",
                                      "pstack-gatekeeper", "HEAD:refs/heads/private"], cwd=linked,
                                     env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(private.returncode, 0, private.stderr)
            self.assertIn("Pipeline started", private.stderr)
            head = run("git", "rev-parse", "HEAD", cwd=linked)

            def private_run(*, completed=False):
                with closing(sqlite3.connect(f"file:{home}/state.sqlite?mode=ro", uri=True)) as db:
                    for _ in range(150):
                        rows = db.execute("select id,intent,omit_intent,status,awaiting_agent_since,error "
                                          "from runs where head_sha=? and branch in ('private','refs/heads/private')",
                                          (head,)).fetchall()
                        if rows and (rows[0][3] in ("completed", "failed") or not completed and rows[0][4] is not None):
                            break
                        time.sleep(0.1)
                    self.assertEqual(len(rows), 1, rows)
                    run_id, intent, omit, status, since, error = rows[0]
                    self.assertEqual((intent, omit), ("Private fixture", 1))
                    steps = dict(db.execute("select step_name,status from step_results where run_id=?", (run_id,)))
                    if completed:
                        self.assertEqual(status, "completed", (error, steps))
                        self.assertIsNone(since)
                        for step in ("intent", "rebase", "review", "test", "document", "lint"):
                            self.assertEqual(steps[step], "completed", step)
                    else:
                        self.assertEqual(status, "running", error)
                        self.assertIsNotNone(since, rows)
                        self.assertEqual(steps["review"], "awaiting_approval")
                    for step in ("push", "pr", "ci"):
                        self.assertEqual(steps[step], "skipped")
                    return run_id

            run_id = private_run()
            trial.stop(run, binary)
            run(binary, "daemon", "start")
            self.assertEqual(private_run(), run_id)
            trial.stop(run, binary)
            self.assertTrue(any("recovered run left parked" in line and run_id in line
                                for line in (home / "logs/daemon.log").read_text().splitlines()))
            self.assertEqual(run("git", "show-ref", cwd=origin), refs)
            self.assertFalse(validation.exists())
            fake.write_text("""#!/bin/sh
cat >/dev/null
cat fixture.txt >/dev/null || exit 1
echo '{"type":"result","subtype":"success","result":"ok","structured_output":{"findings":[],"summary":"Read fixture.txt","tested":["cat fixture.txt"],"testing_summary":"Read private fixture","artifacts":[{"label":"cat fixture.txt","content":"private validation"}],"scenarios":[{"name":"read fixture","live":true,"result":"pass","evidence":"cat fixture.txt","reason":""}],"verdict":"go","risk_level":"low","risk_rationale":"fixture","risk_scope":"source-or-external","reviewed_paths":["fixture.txt"]}}'
""")
            run(binary, "daemon", "start")
            run(binary, "axi", "respond", "--run", run_id, "--step", "review", "--action", "approve",
                "--wait", "25s", cwd=linked)
            self.assertEqual(private_run(completed=True), run_id)
            self.assertEqual(validation.read_text().splitlines(), ["test", "lint"])
            self.assertEqual(run("git", "show-ref", cwd=origin), refs)
        finally:
            if os.path.lexists(home / "socket"):
                trial.stop(run, binary)

    def check_activation(self, package):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            root = Path(directory).resolve()
            origin, checkout = root / "origin", root / "clone"
            path, calls = record_mise(root)
            env = dict(HOME=str(root), XDG_STATE_HOME=str(root), PATH=path, GIT_ALLOW_PROTOCOL="file",
                       GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_AUTHOR_NAME="fixture", GIT_COMMITTER_NAME="fixture",
                       GIT_AUTHOR_EMAIL="fixture@example.org", GIT_COMMITTER_EMAIL="fixture@example.org")
            launcher = package / "bin/pstack-gatekeeper"

            def run(*args, cwd=checkout):
                return subprocess.check_output(args, env=env, cwd=cwd, text=True, timeout=60).strip()

            local_upstream = checkout / ".no-mistakes.yaml"
            upstream_index = None

            def check_upstream():
                if upstream_index is not None:
                    self.assertEqual(local_upstream.read_bytes(), working)
                    self.assertEqual(run("git", "ls-files", "--stage", "--", local_upstream.name), upstream_index)

            def preview(*args):
                result = json.loads(run(launcher, *args))
                check_upstream()
                return result

            linked = root / "linked"

            def snapshot():
                sibling = (run("git", "status", "--porcelain", cwd=linked),
                           run("git", "ls-files", "--stage", cwd=linked),
                           run("git", "config", "--list", cwd=linked)) if linked.exists() else None
                return ((checkout / ".git/config").read_bytes(), run("git", "status", "--porcelain"),
                        run("git", "show-ref"), run("git", "show-ref", cwd=origin),
                        run("git", "symbolic-ref", "HEAD"), run("git", "ls-files", "--stage"),
                        run("git", "worktree", "list", "--porcelain"), sibling)

            def refuse(*args, expected=None, launch_env=env):
                before = snapshot() if expected is None else expected
                result = subprocess.run([launcher, *args], env=launch_env, cwd=checkout, capture_output=True, timeout=60)
                self.assertEqual(result.returncode, 2, result)
                self.assertEqual(json.loads(result.stdout)["route"], "hold")
                self.assertEqual(snapshot(), before)
                check_upstream()
                return json.loads(result.stdout)["reason"]

            run("git", "init", "-qb", "main", origin, cwd=root)
            (origin / "mise.toml").write_text('[tasks.lint]\nrun = "touch RAN"\n')
            run("git", "add", ".", cwd=origin)
            run("git", "commit", "-qm", "task", cwd=origin)
            run("git", "clone", "-q", origin, checkout, cwd=root)
            run("git", "remote", "set-url", "origin", "https://unknown.invalid/org/project")
            refuse("activate")
            refuse("draft")
            run("git", "remote", "set-url", "origin", origin)
            refuse("activate", "--pr-target", "https://github.com/parent/project")
            refuse("draft", "--lint", "touch RAN")
            run("git", "branch", "other")
            run("git", "config", "extensions.worktreeConfig", "true")
            run("git", "remote", "add", "archive", root / "archive.git")
            run("git", "config", "fixture.keep", "unrelated setting")
            before = snapshot()
            local = preview("activate")
            team = preview("draft")
            self.assertEqual(local["publication"], {"pr": str(origin), "push": str(origin)})
            self.assertEqual(local["worktrees"], [str(checkout)])
            self.assertEqual(local["branch"], "main")
            self.assertEqual(local["proposed"]["owner"], "pstack-gatekeeper")
            edit = local["proposed"]["add_remote"]
            self.assertEqual(edit["config"], str(checkout / ".git/config"))
            self.assertEqual(edit["key"], "remote.pstack-gatekeeper.url")
            self.assertEqual(edit["fetch"], edit["push"])
            self.assertEqual(Path(edit["fetch"]).parent,
                             Path(local["state"]) / "{generation}/pstack-gatekeeper/repos")
            self.assertIn("generated", edit["generation"])
            self.assertEqual(local["proposed"]["service"], "stopped")
            state = root / "pstack/gatekeeper" / hashlib.sha256(os.fsencode(checkout / ".git")).hexdigest()[:16]
            self.assertEqual(local["state"], str(state))
            home = state / "{generation}/pstack-gatekeeper"
            gate = home / "repos" / (hashlib.sha256(os.fsencode(checkout)).hexdigest()[:12] + ".git")
            self.assertEqual(edit["fetch"], str(gate))
            created = {
                "registration": str(state / "registered"),
                "manifest": str(home.parent / "manifest.json"),
                "license": str(home / "LICENSE"),
                "build": str(home / "build"),
                "lock": str(home / "daemon.lock"),
                "local_config": str(home / "config.yaml"),
                "engine": str(home / "pstack-gatekeeper"),
                "database": str(home / "state.sqlite"),
                "bare_repository": str(gate),
                "receive_hooks": [str(gate / "hooks" / name) for name in ("pre-receive", "post-receive")],
            }
            self.assertEqual(local["proposed"]["create"], created)
            self.assertFalse(local["proposed"]["intent.publish_intent"])
            self.assertNotIn("ci:", team["diff"])
            override = preview("draft", "--rebase-behind", "--no-carry-review-on-replay")
            self.assertIn("rebase_behind: true", override["diff"])
            self.assertIn("carry_review_on_replay: false", override["diff"])
            self.assertEqual(team["templates"], [])
            self.assertNotIn("template:", team["diff"])
            self.assertNotIn("lint:", team["diff"])
            self.assertEqual(team["lint"], {"command": "mise run lint", "source": "mise.toml"})
            self.assertEqual(snapshot(), before)
            refuse("activate", "--accept", team["digest"])
            refuse("draft", "--accept", local["digest"])
            trial = root / "pstack-gatekeeper-trial"
            trial.mkdir()
            config = trial / "config.yaml"
            overrides = b"ci: {rebase_behind: true}\npr: {appendix: full}\n"
            config.write_bytes(overrides)
            selected = dict(env, PSTACK_GATEKEEPER_HOME=str(trial))
            settings = json.loads(subprocess.check_output([launcher, "config", "show"], cwd=checkout,
                                                         env=selected, timeout=60))
            self.assertEqual(settings["local_config"], str(config))
            ci_keys = ("ci.rebase_behind", "ci.carry_review_on_replay")
            for key in ci_keys:
                self.assertIn("team policy", preview("config", "explain", key)["change"])

            def check_trial_advice(editable):
                for key in ci_keys:
                    trial_info = json.loads(subprocess.check_output([launcher, "config", "explain", key],
                                                                    cwd=checkout, env=selected, timeout=60))
                    self.assertEqual("Edit config.yaml" in trial_info["change"], editable, trial_info)
                    if not editable:
                        self.assertIn("team policy", trial_info["change"])

            check_trial_advice(True)
            config.chmod(0o400)
            check_trial_advice(False)
            config.unlink()
            check_trial_advice(True)
            trial.chmod(0o500)
            try:
                check_trial_advice(False)
            finally:
                trial.chmod(0o700)
            config.write_bytes(overrides)
            self.assertTrue(settings["effective"]["ci.rebase_behind"]["value"])
            self.assertEqual(settings["effective"]["pr.appendix"]["value"], "full")
            second = root / "other" / trial.name
            second.mkdir(parents=True)
            (second / "config.yaml").write_bytes(overrides)
            changed = dict(env, PSTACK_GATEKEEPER_HOME=str(second))
            first_draft, second_draft = (
                json.loads(subprocess.check_output([launcher, "draft"], cwd=checkout, env=home, timeout=60))
                for home in (selected, changed))
            self.assertEqual(first_draft["local_config"], str(config))
            self.assertEqual(second_draft["local_config"], str(second / "config.yaml"))
            self.assertEqual(first_draft["current_settings"], second_draft["current_settings"])
            self.assertEqual(first_draft["diff"], second_draft["diff"])
            self.assertIn("Approval is stale", refuse("draft", "--accept", first_draft["digest"], launch_env=changed))
            self.assertEqual((second / "config.yaml").read_bytes(), overrides)
            for options in ((), ("--accept", local["digest"])):
                self.assertIn("PSTACK_GATEKEEPER_HOME", refuse("activate", *options, launch_env=selected))
            self.assertEqual(config.read_bytes(), overrides)
            self.assertFalse(os.path.lexists(local["state"]))
            run("git", "remote", "set-url", "origin", "https://github.com/example/project.git")
            masked = (b"pr: {appendix: full}\nrepository_overrides:\n"
                      b"  https://github.com/example/project:\n    pr: {appendix: minimal}\n")
            updated = masked.replace(b"full", b"collapsed")
            config.write_bytes(masked)
            original = json.loads(subprocess.check_output([launcher, "draft"], cwd=checkout, env=selected, timeout=60))
            config.write_bytes(updated)
            revised = json.loads(subprocess.check_output([launcher, "draft"], cwd=checkout, env=selected, timeout=60))
            self.assertEqual(original["current_settings"]["pr.appendix"]["value"], "minimal")
            for field in ("local_config", "current_settings", "diff"):
                self.assertEqual(original[field], revised[field])
            self.assertNotEqual(original["digest"], revised["digest"])
            self.assertIn("Approval is stale", refuse("draft", "--accept", original["digest"], launch_env=selected))
            self.assertEqual(config.read_bytes(), updated)
            self.assertFalse(os.path.lexists(local["state"]))
            self.assertFalse(os.path.lexists(checkout / ".pstack-gatekeeper.yaml"))
            path = checkout / ".pstack-gatekeeper.yaml"
            receipt = json.loads((package / "receipt.json").read_bytes())
            engine = package / "libexec" / receipt["build"] / "pstack-gatekeeper"

            def check_policy(reviewed, *extra):
                written = path.read_bytes()
                self.assertEqual(written, b"".join(line[1:] for line in reviewed["diff"].encode().splitlines(True)[3:]))
                loaded = json.loads(subprocess.check_output([engine, "pstack-check-draft"], input=written,
                                                            cwd=checkout, env=env, timeout=10))
                self.assertCountEqual(loaded["protected_paths"], [path.name, *extra])
                return loaded

            github = preview("draft")
            preview("draft", "--accept", github["digest"])
            check_policy(github, ".github/workflows/**", ".github/rulesets/**")
            path.unlink()
            config.write_bytes(overrides)
            run("git", "remote", "set-url", "origin", origin)
            shim = root / "git"
            race_env = dict(env, PATH=str(root) + os.pathsep + env["PATH"], REAL_GIT=shutil.which("git"))
            blob = run("git", "rev-parse", "HEAD:mise.toml")
            alternate = dict(env, GIT_INDEX_FILE=str(root / "alternate-index"))
            run("git", "update-index", "--add", "--cacheinfo", f"100644,{blob},{path.name}")
            self.assertEqual(run("git", "ls-files", "--", path.name), path.name)
            self.assertEqual(subprocess.check_output(["git", "ls-files", "--", path.name],
                                                     cwd=checkout, env=alternate), b"")
            for command, plan in (("draft", team), ("activate", local)):
                for options in ((), ("--accept", plan["digest"])):
                    self.assertIn("GIT_INDEX_FILE", refuse(command, *options, launch_env=alternate))
            self.assertFalse(os.path.lexists(path))
            self.assertFalse(os.path.lexists(local["state"]))
            run("git", "update-index", "--force-remove", path.name)

            def refuse_during_discovery(mutation, restore):
                shim.write_text(f"""#!/bin/sh
set -e
if [ "$3" = ls-tree ] && [ "$4" = -rz ]; then
    "$REAL_GIT" {mutation}
fi
exec "$REAL_GIT" "$@"
""")
                shim.chmod(0o755)
                run("git", *mutation.split())
                expected = snapshot()
                run("git", *restore.split())
                approval = preview("draft")["digest"]
                refuse("draft", "--accept", approval, expected=expected, launch_env=race_env)
                run("git", *restore.split())

            refuse_during_discovery("symbolic-ref HEAD refs/heads/other", "symbolic-ref HEAD refs/heads/main")
            refuse_during_discovery(f"update-index --add --cacheinfo 100644,{blob},.pstack-gatekeeper.yaml",
                                    "update-index --force-remove .pstack-gatekeeper.yaml")
            refuse_during_discovery("worktree add -q --detach ../linked", "worktree remove ../linked")
            self.assertEqual(snapshot(), before)
            self.assertFalse(Path(local["state"]).exists())
            run("git", "worktree", "add", "-q", "--detach", state)
            self.assertIn("outside the checkout", refuse("activate"))
            self.assertEqual(run("git", "status", "--porcelain", cwd=state), "")
            run("git", "worktree", "remove", state)
            run("git", "worktree", "add", "-q", "--detach", linked)
            self.assertIn("outside the checkout", refuse("activate", launch_env=dict(env, XDG_STATE_HOME=str(linked))))
            refuse_during_discovery("-C ../linked config --worktree remote.origin.pushurl ../other",
                                    "-C ../linked config --worktree --unset remote.origin.pushurl")
            retained = state / "retained"
            for rule in ("insteadOf", "pushInsteadOf"):
                key = "url.https://other.invalid/." + rule
                run("git", "config", "--worktree", key, state, cwd=linked)
                approval = preview("activate")["digest"]
                self.assertFalse(os.path.lexists(state))
                self.assertIn("rewrite", refuse("activate", "--accept", approval))
                self.assertFalse((state / "registered").exists())
                self.assertFalse(os.path.lexists(state))
                state.mkdir(mode=0o700, parents=True)
                retained.write_bytes(b"existing state")
                self.assertIn("rewrite", refuse("activate", "--accept", approval))
                self.assertEqual(list(state.iterdir()), [retained])
                self.assertEqual(retained.read_bytes(), b"existing state")
                retained.unlink()
                state.rmdir()
                run("git", "config", "--worktree", "--unset", key, cwd=linked)
            key = "url.https://other.invalid/.pushInsteadOf"
            shim.write_text("""#!/bin/sh
set -e
if [ "$1" = worktree ] && [ "$2" = list ] && [ -f .git/config.lock ] && [ -d "$STATE" ]; then
    "$REAL_GIT" -C ../linked config --worktree "$KEY" "$STATE"
fi
exec "$REAL_GIT" "$@"
""")
            late = dict(race_env, KEY=key, STATE=str(state))
            for existing in (False, True):
                if existing:
                    state.mkdir(mode=0o700)
                    retained.write_bytes(b"existing state")
                run("git", "config", "--worktree", key, state, cwd=linked)
                expected = snapshot()
                run("git", "config", "--worktree", "--unset", key, cwd=linked)
                approval = preview("activate")["digest"]
                self.assertIn("rewrite", refuse("activate", "--accept", approval, expected=expected, launch_env=late))
                run("git", "config", "--worktree", "--unset", key, cwd=linked)
                if existing:
                    self.assertEqual(list(state.iterdir()), [retained])
                    self.assertEqual(retained.read_bytes(), b"existing state")
                    retained.unlink()
                    state.rmdir()
                else:
                    self.assertFalse(os.path.lexists(state))
            run("git", "worktree", "remove", linked)
            self.assertEqual(snapshot(), before)
            config_before = run("git", "config", "--null", "--list").split("\0")
            activated = preview("activate", "--accept", local["digest"])
            self.assertEqual(activated["status"], "managed")
            self.assertRegex(activated["generation"], r"^[0-9a-f]{8}$")
            target = edit["fetch"].replace("{generation}", activated["generation"])
            self.assertCountEqual(run("git", "config", "--null", "--list").split("\0"),
                                  [*config_before, edit["key"] + "\n" + target])
            self.assertEqual(run("git", "config", "--file", edit["config"], "--get-all", edit["key"]), target)
            for flags in ((), ("--push",)):
                self.assertEqual(run("git", "remote", "get-url", *flags, "--all", "pstack-gatekeeper"), target)
                self.assertEqual(run("git", "remote", "get-url", *flags, "--all", "origin"), str(origin))
            self.assertEqual(preview("status")["owner"], "pstack-gatekeeper")
            actual = preview("config", "show")
            for key, pattern in created.items():
                if key == "receive_hooks":
                    for hook in pattern:
                        self.assertTrue(os.access(hook.replace("{generation}", activated["generation"]), os.X_OK))
                    continue
                destination = Path(pattern.replace("{generation}", activated["generation"]))
                self.assertTrue(destination.is_dir() if key == "bare_repository" else destination.is_file(), key)
                if key == "local_config":
                    self.assertEqual(actual["local_config"], str(destination))
            engine = created["engine"].replace("{generation}", activated["generation"])
            generated = Path(actual["local_config"])
            original = generated.read_bytes()
            for key in ci_keys:
                advice = preview("config", "explain", key)["change"]
                self.assertIn("read-only", advice)
                self.assertIn("team policy", advice)
                self.assertNotIn("Edit config.yaml", advice)
            generated.write_bytes(original + b"\n")
            conflict = preview("status")
            self.assertEqual(conflict["status"], "conflict")
            self.assertIsNone(conflict["owner"])
            refuse("draft")
            generated.write_bytes(original)
            self.assertEqual(preview("status")["owner"], "pstack-gatekeeper")
            self.assertEqual(preview("draft")["status"], "preview")
            installed = actual["effective"]
            for key in ("intent.publish_intent", "test.evidence.store_in_repo", "test.evidence.attach_media"):
                self.assertIs(local["proposed"][key], False, key)
                self.assertIs(installed[key]["value"], False, key)
            self.assertEqual(snapshot()[1:], before[1:])
            self.assertEqual(run("git", "remote", "get-url", "origin"), str(origin))
            self.assertFalse(list(Path(local["state"]).rglob("socket")))
            refuse("activate", "--accept", local["digest"])
            refuse("draft", "--accept", team["digest"])
            refuse("draft", "--no-template", "--accept", preview("draft")["digest"])
            dependency = origin / "vendor/example/.github/pull_request_template.md"
            dependency.parent.mkdir(parents=True)
            dependency.write_text("# Dependency review\n")
            run("git", "add", ".", cwd=origin)
            run("git", "commit", "-qm", "dependency template", cwd=origin)
            run("git", "fetch", "-q", "origin")
            project = preview("draft")
            self.assertEqual(project["templates"], [])
            self.assertNotIn("template:", project["diff"])
            refuse("draft", "--template", str(dependency.relative_to(origin)))
            stale = preview("draft")
            run("git", "commit", "--allow-empty", "-qm", "unrelated", cwd=origin)
            run("git", "fetch", "-q", "origin")
            fresh = preview("draft")
            self.assertNotEqual(stale["default_commit"], fresh["default_commit"])
            self.assertEqual(stale["diff"].encode(), fresh["diff"].encode())
            self.assertIn("Approval is stale", refuse("draft", "--accept", stale["digest"]))
            templates = origin / ".github/PULL_REQUEST_TEMPLATE"
            templates.mkdir(parents=True)
            for name in ("a.md", "b.md"):
                (templates / name).write_text("# Review\n")
            (templates / "link.md").symlink_to("a.md")
            run("git", "add", ".", cwd=origin)
            run("git", "update-index", "--add", "--cacheinfo", "100644", blob, b"unrelated-\xff", cwd=origin)
            run("git", "commit", "-qm", "templates", cwd=origin)
            run("git", "fetch", "-q", "origin")
            self.assertIn(b"unrelated-\xff", subprocess.check_output(
                ["git", "ls-tree", "-rz", "--name-only", "origin/HEAD"], cwd=checkout, env=env).split(b"\0"))
            self.assertIn("digest", preview("draft", "--no-template"))
            refuse("draft", "--accept", fresh["digest"])
            choices = preview("draft")
            self.assertEqual(choices["templates"], [str((templates / name).relative_to(origin))
                                                    for name in ("a.md", "b.md")])
            self.assertNotIn("digest", choices)
            refuse("draft", "--template", "../a.md")
            args = ("draft", "--template", choices["templates"][0], "--lint", "mise run lint")
            draft = preview(*args)
            refuse(*args, "--appendix", "full", "--accept", draft["digest"])
            saved = snapshot()
            preview(*args, "--accept", draft["digest"])
            check_policy(draft)
            self.assertEqual(path.read_text(), "".join(line[1:] for line in draft["diff"].splitlines(True)[3:]))
            self.assertIn("mise run lint", path.read_text())
            self.assertIn(choices["templates"][0], path.read_text())
            self.assertEqual(snapshot(), (saved[0], "?? " + path.name, *saved[2:]))
            self.assertFalse((checkout / "RAN").exists())
            self.assertEqual(calls.read_bytes(), b"")
            edited = b"# Local edits after drafting\r\n"
            path.write_bytes(edited)
            refuse(*args, "--accept", draft["digest"])
            self.assertEqual(path.read_bytes(), edited)

            path.unlink()
            staged = b"protected_paths: [staged/**]\n"
            working = b"protected_paths: [working/**]\r\n"
            local_upstream.write_bytes(staged)
            run("git", "add", local_upstream.name)
            upstream_index = run("git", "ls-files", "--stage", "--", local_upstream.name)
            self.assertEqual(subprocess.check_output(["git", "show", ":" + local_upstream.name],
                                                     cwd=checkout, env=env), staged)
            local_upstream.write_bytes(working)
            (origin / ".no-mistakes.yaml").write_text(
                "protected_paths: [private/**]\npr: {appendix: full}\nci: {rebase_behind: false}\n")
            run("git", "add", ".", cwd=origin)
            run("git", "commit", "-qm", "old policy", cwd=origin)
            run("git", "fetch", "-q", "origin")
            imported = preview("draft", "--import-policy", "--no-template")
            self.assertIn("private/**", imported["diff"])
            self.assertIn("full", imported["diff"])
            self.assertIn("rebase_behind: false", imported["diff"])
            self.assertFalse(path.exists())
            refuse("draft", "--no-template", "--accept", imported["digest"])
            preview("draft", "--import-policy", "--no-template", "--accept", imported["digest"])
            check_policy(imported, "private/**")
            self.assertIn("private/**", path.read_text())
            edited = b"# Local edits after import\nprotected_paths: [custom/**]\n"
            path.write_bytes(edited)
            refuse("draft", "--import-policy", "--no-template", "--accept", imported["digest"])
            self.assertEqual(path.read_bytes(), edited)
            path.unlink()
            (origin / ".no-mistakes.yaml").write_text("pr: {template: ../wrong.md}\n")
            run("git", "commit", "-qam", "invalid template path", cwd=origin)
            run("git", "fetch", "-q", "origin")
            refuse("draft", "--import-policy", "--no-template")
            refuse("draft", "--import-policy", "--template", choices["templates"][0])
            (origin / ".no-mistakes.yaml").write_text(
                "protected_paths: [private/**]\npr: {template: deleted.md}\nci: {rebase_behind: false}\n")
            run("git", "commit", "-qam", "missing upstream template", cwd=origin)
            run("git", "fetch", "-q", "origin")
            refuse("draft", "--import-policy")
            refuse("draft", "--import-policy", "--template", "deleted.md")
            replacement = choices["templates"][0]
            for selection in (("--no-template",), ("--template", replacement)):
                args = ("draft", "--import-policy", *selection)
                reviewed = preview(*args)
                self.assertEqual(reviewed["imported"]["pr"]["template"], "deleted.md")
                self.assertNotIn("deleted.md", reviewed["diff"])
                self.assertIn("private/**", reviewed["diff"])
                self.assertIn("rebase_behind: false", reviewed["diff"])
                if selection == ("--no-template",):
                    self.assertNotIn("template:", reviewed["diff"])
                else:
                    self.assertIn(replacement, reviewed["diff"])
                preview(*args, "--accept", reviewed["digest"])
                check_policy(reviewed, "private/**")
                self.assertEqual(path.read_text(), "".join(line[1:] for line in reviewed["diff"].splitlines(True)[3:]))
                path.unlink()
            (origin / "mise.toml").write_text('[tasks.lint]\n[tasks.gate-lint]\nrun = ["touch RAN"]\n')
            run("git", "commit", "-qam", "fallback lint", cwd=origin)
            run("git", "fetch", "-q", "origin")
            self.assertEqual(preview("draft", "--no-template")["lint"]["command"], "mise run gate-lint")
            refuse("draft", "--no-template", "--lint", "mise run lint")
            confirmed = preview("draft", "--no-template", "--lint", "mise run gate-lint")
            self.assertIn("mise run gate-lint", confirmed["diff"])
            self.assertFalse((checkout / "RAN").exists())
            self.assertEqual(calls.read_bytes(), b"")

            for pr, expected in (({"publish_intent": True}, True), ({"publish_intent": False}, False),
                                 ({"publish_intent": None}, False), ({}, False)):
                (origin / local_upstream.name).write_text(json.dumps({"pr": pr, "protected_paths": ["private/**"]}))
                run("git", "commit", "-qam", "import publication choice", cwd=origin)
                run("git", "fetch", "-q", "origin")
                args = ("draft", "--import-policy", "--no-template")
                reviewed = preview(*args)
                preview(*args, "--accept", reviewed["digest"])
                loaded = check_policy(reviewed, "private/**")
                self.assertIs(loaded["pr"]["publish_intent"], expected, pr)
                self.assertIn("private/**", loaded["protected_paths"])
                path.unlink()

            command = "touch RAN # before\u0085after"
            protected = "private\u0085files/**"
            template = "review\u2028form.md"
            (origin / template).write_text("# Review\n")
            upstream = origin / ".no-mistakes.yaml"
            (origin / "mise.toml").write_bytes(b"[tasks]\nlint = '\xff'\n")
            upstream.write_text(json.dumps({"commands": {"lint": command}, "protected_paths": [protected],
                                            "pr": {"template": template, "appendix": "full"},
                                            "ci": {"rebase_behind": False}}))
            run("git", "add", ".", cwd=origin)
            run("git", "commit", "-qm", "Unicode policy", cwd=origin)
            run("git", "fetch", "-q", "origin")
            before = snapshot()
            suggested = preview("draft", "--import-policy")
            self.assertEqual(suggested["lint"], {"command": command, "source": upstream.name})
            self.assertNotIn("lint:", suggested["diff"])
            self.assertEqual(snapshot(), before)
            args = ("draft", "--import-policy", "--lint", command)
            self.assertIn("Approval is stale", refuse(*args, "--accept", suggested["digest"], expected=before))
            reviewed = preview(*args)
            preview(*args, "--accept", reviewed["digest"])
            check_policy(reviewed, protected)
            upstream.unlink()
            (origin / path.name).write_bytes(path.read_bytes())
            run("git", "add", ".", cwd=origin)
            run("git", "commit", "-qm", "reviewed policy", cwd=origin)
            run("git", "fetch", "-q", "origin")
            effective = preview("config", "show")["effective"]
            self.assertEqual(effective["commands.lint"]["value"], command)
            self.assertIn(protected, effective["protected_paths"]["value"])
            self.assertEqual(effective["pr.template"]["value"], template)
            self.assertEqual(effective["pr.appendix"]["value"], "full")
            self.assertIs(effective["ci.rebase_behind"]["value"], False)
            self.assertFalse((checkout / "RAN").exists())
            self.assertEqual(calls.read_bytes(), b"")


class DraftDiscovery(unittest.TestCase):
    def test_project_template_locations(self):
        discover = runpy.run_path(str(RECIPE.parent / "gatekeeper/bin/pstack-gatekeeper"))["discover"]
        git = runpy.run_path(str(WRAPPER))["git"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            git("-C", root, "init", "-q")
            search_path, calls = record_mise(root / ".git")
            self.enterContext(patch.dict(os.environ, PATH=search_path))
            project = ["Pull_Request_Template.md", "PULL_REQUEST_TEMPLATE/Root.MD",
                       "docs/pull_request_template.md", "docs/PULL_REQUEST_TEMPLATE/Docs.md",
                       ".github/PULL_REQUEST_TEMPLATE.md", ".github/pull_request_template/Feature.md"]
            nested = ["vendor/docs/pull_request_template.md", "vendor/.github/PULL_REQUEST_TEMPLATE/example.md",
                      "docs/examples/PULL_REQUEST_TEMPLATE.md", ".github/PULL_REQUEST_TEMPLATE/nested/other.md"]
            for name in project + nested:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# Review\n")
            git("-C", root, "add", ".")
            tree = git("-C", root, "write-tree")
            self.assertCountEqual(discover(root, tree)[0], project)
            self.assertEqual(calls.read_bytes(), b"")

    def test_only_trusted_inputs(self):
        launcher = runpy.run_path(str(RECIPE.parent / "gatekeeper/bin/pstack-gatekeeper"))
        git = runpy.run_path(str(WRAPPER))["git"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            git("-C", root, "init", "-q")
            search_path, calls = record_mise(root / ".git")
            self.enterContext(patch.dict(os.environ, PATH=search_path))
            (root / "mise.toml").write_text('[tasks.lint]\nrun = "touch RAN"\n')
            (root / "pull_request_template.md").write_text("# Test")
            git("-C", root, "add", ".")
            sha = git("-C", root, "write-tree")
            (root / "mise.toml").unlink()
            (root / "pull_request_template.md").unlink()
            self.assertEqual(launcher["discover"](root, sha),
                             (["pull_request_template.md"], {"command": "mise run lint", "source": "mise.toml"}))
            git("-C", root, "config", "core.autocrlf", "false")
            for blob, expected in ((b'[tasks.lint]\r\nrun = "touch RAN"\r\n', {"command": "mise run lint", "source": "mise.toml"}),
                                   (b'[tasks.lint]\nrun = "\xff"\n', None)):
                (root / "mise.toml").write_bytes(blob)
                git("-C", root, "add", "mise.toml")
                tree = git("-C", root, "write-tree")
                self.assertEqual(launcher["discover"](root, tree), (["pull_request_template.md"], expected))
            for invalid in ('"  "', '{}', '{run = ""}', '{run = []}', '{run = ["ok", 1]}'):
                (root / "mise.toml").write_text(f'[tasks]\nlint = {invalid}\ngate-lint = {invalid}\n')
                git("-C", root, "add", "mise.toml")
                tree = git("-C", root, "write-tree")
                self.assertIsNone(launcher["discover"](root, tree)[1])
            self.assertFalse((root / "RAN").exists())
            self.assertEqual(calls.read_bytes(), b"")
            with self.assertRaises(ValueError):
                launcher["enrollment"]({"status": "conflict", "reason": "disputed"}, None, None, git, None)
