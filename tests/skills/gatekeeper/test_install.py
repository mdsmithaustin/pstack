import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import unittest

from tools import test_gate_readiness, test_managed_gate

ROOT = Path(__file__).resolve().parents[3]


def linked_files(document):
    links = re.findall(r"\]\(([^)]+)\)", document.read_text())
    return {(document.parent / link).resolve(strict=True) for link in links}


class Gatekeeper(unittest.TestCase):
    def install(self, project, env, *options):
        stock = project / ".agents/skills/no-mistakes/SKILL.md"
        stock.parent.mkdir(parents=True)
        stock.write_text("user copy")
        config = project / ".git/config"
        before = config.read_bytes()
        # GK-2 "Document these dependencies for selective installs."
        examples = re.findall(r"^```sh\n(.*?)^```$", (ROOT / "README.md").read_text(), re.M | re.S)
        command, = [args for args in map(shlex.split, examples) if "gatekeeper" in args]
        self.assertEqual(command[:4], ["npx", "skills", "add", "mdsmithaustin/pstack"])
        self.assertIn(command[4], ("--skill", "-s"))
        self.assertCountEqual(command[5:], ["gatekeeper", "poteto-mode", "anyharness"])
        env = dict(env, DISABLE_TELEMETRY="1", CI="1")
        subprocess.run(["skills", "add", str(ROOT), *command[4:],
                        "--agent", "codex", "claude-code", "--yes", *options],
                       check=True, cwd=project, env=env, timeout=90)
        # GK-5 "Do not register upstream names as aliases."
        self.assertEqual(stock.read_text(), "user copy")
        installed = project / ".claude/skills"
        entry = installed / "gatekeeper/SKILL.md"
        self.assertEqual(entry.parent.is_symlink(), "--copy" not in options)
        listing = subprocess.check_output(["skills", "list", "--project", "--agent", "claude-code", "--json"],
                                          cwd=project, env=env, timeout=90)
        self.assertCountEqual([row["name"] for row in json.loads(listing) if row["path"]], command[5:])
        self.assertFalse((installed / "no-mistakes").exists())
        # GK-6 "Installation alone never enrolls a repository."
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse((project / ".no-mistakes.yaml").exists())
        links = linked_files(entry)
        for dependency in ("anyharness/references/harness-adapter.md",
                           "poteto-mode/references/gated-publish.md",
                           "poteto-mode/references/usage-limit-recovery.md"):
            self.assertIn((installed / dependency).resolve(), links)
        return installed / "poteto-mode"

    def test_restore_missing_dependency_link(self):
        names = ("anyharness", "poteto-mode")
        for missing in names:
            with self.subTest(missing=missing):
                fixture = test_gate_readiness.Readiness()
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
                fixture.gate()
                mode = self.install(fixture.repo, fixture.env)
                installed = mode.parent
                entry = installed / "gatekeeper/SKILL.md"
                dependencies = linked_files(entry)
                config = fixture.repo / ".git/config"
                before = config.read_bytes()
                edits = {}
                for name in names:
                    edited = installed / name / "SKILL.md"
                    edits[edited] = edited.read_bytes() + b"\nLocal project instructions\n"
                    edited.write_bytes(edits[edited])
                link = installed / missing
                shared = fixture.repo / ".agents/skills" / missing
                self.assertTrue(link.is_symlink())
                self.assertTrue(link.samefile(shared))
                link.unlink()
                self.assertFalse(os.path.lexists(link))
                self.assertFalse((link / "SKILL.md").exists())
                self.assertTrue((shared / "SKILL.md").is_file())

                link.symlink_to(os.path.relpath(shared, installed), target_is_directory=True)

                self.assertTrue(link.is_symlink())
                self.assertTrue(link.samefile(shared))
                self.assertEqual(linked_files(entry), dependencies)
                for edited, custom in edits.items():
                    self.assertEqual(edited.read_bytes(), custom)
                self.assertEqual(config.read_bytes(), before)
                self.assertFalse((fixture.repo / ".no-mistakes.yaml").exists())
                result = subprocess.check_output([sys.executable, "-IB", mode / "scripts/no-mistakes.py",
                                                  "readiness"], cwd=fixture.repo, env=fixture.env)
                self.assertEqual(json.loads(result)["status"], "upstream")
                self.assertFalse(fixture.marker.exists())

    def test_selective_install_contains_only_runtime_scripts(self):
        """L-1 "And you are correct skill directories should only include scripts the skill uses at run time."
        L-3 "I don’t want to use coding agent hooks"
        """
        build_files = {"package-gatekeeper.py", "pstack-gatekeeper", "isolate.py", "fixtures.patch",
                       "publication.patch", "storage.patch", "wrapper.patch"}
        for options in ((), ("--copy",)):
            for shortcut in ((), ("gatekeeper",)):
                with self.subTest(options=options, shortcut=shortcut):
                    fixture = test_gate_readiness.Readiness()
                    self.addCleanup(fixture.doCleanups)
                    fixture.setUp()
                    env = dict(fixture.env, DISABLE_TELEMETRY="1", CI="1")
                    skills = ("poteto-mode", "anyharness", *shortcut)
                    subprocess.run(["skills", "add", str(ROOT), "--skill", *skills, "--agent",
                                    "codex", "claude-code", "--yes", *options],
                                   check=True, cwd=fixture.repo, env=env, timeout=90)
                    installed = fixture.repo / ".claude/skills"
                    mode = installed / "poteto-mode"
                    self.assertEqual(mode.is_symlink(), "--copy" not in options)
                    self.assertEqual((installed / "gatekeeper").exists(), bool(shortcut))
                    for name in skills:
                        self.assertTrue((installed / name / "SKILL.md").is_file())
                        self.assertFalse(build_files.intersection(p.name for p in (installed / name).rglob("*")))
                    result = subprocess.check_output([sys.executable, "-IB", mode / "scripts/no-mistakes.py",
                                                      "readiness"], cwd=fixture.repo, env=env)
                    self.assertEqual(json.loads(result)["status"], "off")
                    for path in (".claude/settings.json", ".claude/settings.local.json", ".codex/hooks.json"):
                        self.assertFalse((fixture.repo / path).exists())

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
        (fixture.repo / ".agents/skills/gatekeeper").rename(fixture.root / "removed-codex")
        self.assertEqual(fixture.call("readiness"), result)
        publish = mode / "references/gated-publish.md"
        self.assertIn(publish.resolve(), linked_files(mode / "references/usage-limit-recovery.md"))
        self.assertIn(publish.resolve(), linked_files(mode / "SKILL.md"))

    def test_reference_compatibility(self):
        """Mixed installs led b976a0b7 to read stock guidance during version discovery (sw/1022)."""
        for options in ((), ("--copy",)):
            with self.subTest(options=options):
                fixture = test_gate_readiness.Readiness()
                self.addCleanup(fixture.doCleanups)
                fixture.setUp()
                mode = self.install(fixture.repo, fixture.env, *options)
                script = mode.parent / "gatekeeper/scripts/check-references.py"

                def check():
                    return subprocess.run([sys.executable, "-IB", script], cwd=fixture.repo,
                                          env=fixture.env, capture_output=True, text=True, timeout=10)

                self.assertEqual(check().returncode, 0)
                for name in ("gated-publish.md", "usage-limit-recovery.md"):
                    reference = mode / "references" / name
                    original = reference.read_bytes()
                    edited = original + b"Local edits"
                    reference.write_bytes(edited)
                    changed = check()
                    self.assertNotEqual(changed.returncode, 0)
                    self.assertIn(name, changed.stderr)
                    self.assertEqual(reference.read_bytes(), edited)
                    reference.unlink()
                    missing = check()
                    self.assertNotEqual(missing.returncode, 0)
                    self.assertIn(name, missing.stderr)
                    self.assertFalse(reference.exists())
                    reference.write_bytes(original)
                    self.assertEqual(check().returncode, 0)
