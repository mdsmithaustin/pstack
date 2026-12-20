import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

from tools import test_gate_readiness, test_managed_gate

ROOT = Path(__file__).resolve().parents[3]


class Gatekeeper(unittest.TestCase):
    def install(self, project, env, *options):
        stock = project / ".agents/skills/no-mistakes/SKILL.md"
        stock.parent.mkdir(parents=True)
        stock.write_text("user copy")
        config = project / ".git/config"
        before = config.read_bytes()
        subprocess.run(["skills", "add", str(ROOT), "--skill", "gatekeeper", "poteto-mode", "anyharness",
                        "--agent", "codex", "claude-code", "--yes", *options],
                       check=True, cwd=project, env=dict(env, DISABLE_TELEMETRY="1", CI="1"), timeout=90)
        # GK-5 "Do not register upstream names as aliases."
        self.assertEqual(stock.read_text(), "user copy")
        installed = project / ".claude/skills"
        entry = installed / "gatekeeper/SKILL.md"
        self.assertEqual(entry.parent.is_symlink(), "--copy" not in options)
        self.assertIn("\nname: gatekeeper\n", entry.read_text())
        self.assertFalse((installed / "no-mistakes").exists())
        # GK-6 "Installation alone never enrolls a repository."
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse((project / ".no-mistakes.yaml").exists())
        # GK-2 "Document these dependencies for selective installs."
        self.assertIn("--skill gatekeeper poteto-mode anyharness", (ROOT / "README.md").read_text())
        links = re.findall(r"\]\(([^)]+)\)", entry.read_text())
        self.assertIn("../anyharness/references/harness-adapter.md", links)
        self.assertIn("../poteto-mode/references/gated-publish.md", links)
        for link in links:
            self.assertTrue((entry.parent / link).is_file(), link)
        return installed / "poteto-mode"

    def test_symlink(self):
        # GK-1 "Make `/gatekeeper` an explicit entry point for checking, running and recovering a gate."
        fixture = test_gate_readiness.Readiness()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        mode = self.install(fixture.repo, fixture.env)
        wrapper = mode / "scripts/no-mistakes.py"
        for status in ("off", "upstream"):
            if status == "upstream":
                fixture.gate()
            result = subprocess.check_output([sys.executable, "-IB", wrapper, "readiness"],
                                             cwd=fixture.repo, env=fixture.env)
            self.assertEqual(json.loads(result)["status"], status)
            self.assertFalse(fixture.marker.exists())

    def test_copy(self):
        # GK-3 "Consult the upstream skill only for a stock registration."
        fixture = test_managed_gate.ManagedGate()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.change("activate")
        stock = fixture.root / "bin/no-mistakes"
        stock.parent.mkdir()
        stock.write_text('#!/bin/sh\ntouch "$HOME/invoked"\nexit 1\n')
        stock.chmod(0o700)
        fixture.env["PATH"] = str(stock.parent) + os.pathsep + fixture.env["PATH"]
        mode = self.install(fixture.repo, fixture.env, "--copy")
        fixture.wrapper = mode / "scripts/no-mistakes.py"
        result = fixture.call("readiness")
        self.assertEqual(result["status"], "managed")
        self.assertEqual(result["binary"], str(fixture.owner() / "no-mistakes"))
        self.assertEqual(result["environment"], {"NM_HOME": str(fixture.owner())})
        self.assertFalse((fixture.root / "invoked").exists())
        # GK-4 "Poteto Mode must still work without the optional shortcut."
        (mode.parent / "gatekeeper").rename(fixture.root / "removed")
        self.assertEqual(fixture.call("readiness"), result)
        for name in ("gated-publish.md", "usage-limit-recovery.md"):
            self.assertNotIn("gatekeeper/", (mode / "references" / name).read_text())
