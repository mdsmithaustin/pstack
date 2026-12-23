import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from tools import test_gate_readiness, test_managed_gate

ROOT = Path(__file__).resolve().parents[3]
MODE = ROOT / "skills/poteto-mode"


class Routing(unittest.TestCase):
    def setUp(self):
        self.fixture = test_gate_readiness.Readiness()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.env["XDG_STATE_HOME"] = str(self.fixture.home / "state")

    def test_launcher_selection(self):
        """G7-1 "Use the launcher for owner checks in every caller."
        G7-11 "Missing components must never trigger an automatic fallback to the other gate."
        G7-12 "Keep the new skill route opt-in until its launcher is available."
        """
        f = self.fixture
        f.install_launcher()
        config = f.repo / ".git/config"
        before = config.read_bytes()
        args = ("--launcher", str(f.launcher))
        result = f.call("readiness", *args)
        self.assertEqual(result["launcher"], str(f.launcher))
        self.assertEqual(result["worktrees"], [str(f.repo)])
        self.assertEqual(result["status"], "off")
        self.assertNotIn("launcher", f.call("readiness"))
        self.assertEqual(f.call("readiness", *args, "--brief-gated")["status"], "required")
        plan = f.call("plan", "--endpoint", "pr", *args, code=2)
        self.assertEqual(plan["route"], "hold")
        self.assertEqual(plan["launcher"], result["launcher"])
        self.assertEqual(plan["worktrees"], result["worktrees"])
        receipt = f.launcher.parents[1] / "receipt.json"
        receipt.write_text("{}")
        self.assertIn("receipt", f.call("readiness", *args, code=2)["reason"])
        f.launcher.unlink()
        self.assertIn("launcher", f.call("readiness", *args, code=2)["reason"])
        self.assertFalse(f.marker.exists())
        self.assertEqual(config.read_bytes(), before)

    def test_owner_and_competing_routes(self):
        """G7-7 "Route independent upstream installations only after verified identification."
        """
        f = self.fixture
        f.gate()
        self.assertEqual(f.call("readiness")["upstream_binary"], str(f.stock))
        other = f.home / "pstack-gatekeeper"
        f.stock.rename(other)
        f.stock.symlink_to(other)
        self.assertFalse(f.call("readiness")["upstream_cli"])
        self.assertEqual(f.call("plan", "--endpoint", "pr", "--reviewer", "codex/example@high", code=2)["route"], "hold")
        linked = f.home / "other"
        f.git("config", "extensions.worktreeConfig", "true")
        f.git("worktree", "add", "-qb", "other", str(linked))
        f.git("-C", str(linked), "config", "--worktree", "remote.pstack-gatekeeper.url", str(f.home / "trial"))
        self.assertEqual(f.call("readiness")["status"], "conflict")
        self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")
        self.assertFalse(f.marker.exists())

    def test_policy_and_nested_runs(self):
        """G7-11 "Missing components must never trigger an automatic fallback to the other gate."
        """
        f = self.fixture
        policy = f.repo / ".pstack-gatekeeper.yaml"
        policy.write_text("{}")
        f.git("add", policy.name)
        f.git("-c", "user.name=test", "-c", "user.email=fixture", "commit", "-qm", "require gate")
        self.assertEqual(f.call("readiness")["route"], "hold")
        f.git("update-ref", "refs/remotes/origin/main", "HEAD")
        f.git("checkout", "-q", "HEAD~1")
        self.assertEqual(f.call("readiness")["route"], "hold")
        self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")
        f.env["PSTACK_GATEKEEPER_GATE"] = "1"
        self.assertEqual(f.call("readiness", "--launcher", "/missing")["status"], "outer-run")
        self.assertEqual(f.call("plan", "--endpoint", "pr")["route"], "outer-run")

    def test_repair(self):
        """G7-13 "Check selective installs, copies, symlinks, missing dependencies, edited skills and incompatible references."
        """
        for linked in (False, True):
            with self.subTest(linked=linked):
                root = self.fixture.home / str(linked)
                checker = root / "gatekeeper/scripts/check-references.py"
                checker.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / "skills/gatekeeper/scripts/check-references.py", checker)
                reference = root / "poteto-mode/references/gated-publish.md"
                if linked:
                    target = root / "shared"
                    target.mkdir()
                    reference.parents[1].symlink_to(target)
                reference.parent.mkdir(parents=True)
                for data in (None, b"local edits"):
                    if data:
                        reference.write_bytes(data)
                    result = subprocess.run([sys.executable, "-IB", checker], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("restore", result.stderr)
                    self.assertEqual(reference.read_bytes() if reference.exists() else None, data)

    def test_pilot(self):
        """G7-10 "Keep the installed default path working throughout the pilot."
        G7-9 "Poteto Mode still works without the shortcut."
        """
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.change("activate")
        f.env["PATH"] = str(self.fixture.home) + os.pathsep + f.env["PATH"]
        result = f.call("readiness")
        self.assertEqual(result["binary"], str(f.owner() / "no-mistakes"))
        self.assertNotIn("upstream_binary", result)
        self.assertEqual(f.call("rollback")["status"], "preview")
        self.assertFalse((f.root / "invoked").exists())

    def test_shared_rules(self):
        """G7-2 "Keep one gated publication procedure for branch custody, approval, review, retries and recovery."
        G7-8 "Missing dependencies give repair instructions."
        """
        for name in ("gatekeeper", "poteto-mode"):
            entry = (ROOT / "skills" / name / "SKILL.md").read_text()
            self.assertIn("references/gated-publish.md", entry)
        for name in ("gatekeeper", "setup-pstack"):
            entry = (ROOT / "skills" / name / "SKILL.md").read_text()
            self.assertIn("--launcher", entry)
            self.assertIn("restore", entry.lower())
        help_text = subprocess.check_output([sys.executable, MODE / "scripts/gate-exception.py", "--help"], text=True)
        self.assertNotIn("no-mistakes", help_text)
        for path in ("playbooks/babysit.md", "playbooks/shipping.md", "references/usage-limit-recovery.md"):
            self.assertNotIn("no-mistakes", (MODE / path).read_text())

    def test_sync_limits(self):
        """G7-3 "Update the scheduled sync prompt and the run-status diagnostic in `gate-exception.py` together with their assertions."
        G7-4 "Preserve the scheduled exception solely for its named sync branch and draft PR."
        G7-5 "Require all local checks."
        G7-6 "Refuse other branches, ready status, force pushes and merges."
        """
        local = (ROOT / "tools/upstream-sync.sh").read_text()
        self.assertIn("does not relax any local check", local)
        self.assertIn("or publishing any other branch or PR", local)
        action = (ROOT / ".github/workflows/upstream-sync.yml").read_text()
        self.assertIn("stop before pushing or opening a PR", action)
        self.assertIn("PStack Gatekeeper", action)
        self.assertNotIn("authorizes bypassing", action)
