import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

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
