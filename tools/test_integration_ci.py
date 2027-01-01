"""Offline tests for the decisions around real integration builds."""
from contextlib import redirect_stdout
from http.client import IncompleteRead
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_external_pins as pins
import check_gate_upgrade as upgrade
import rebase_integrations as build

ROOT = Path(__file__).resolve().parents[1]
SCAN = runpy.run_path(str(ROOT / "tools/skill-scan/scan.py"))


class IntegrationCI(unittest.TestCase):
    def test_pr_requires_a_base_and_propagates_failure_before_artifacts(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, GITHUB_EVENT_NAME="pull_request"):
            output = Path(temp) / "result"
            args = ["build", "--output", str(output)]
            with patch.object(sys, "argv", args), self.assertRaises(SystemExit):
                build.main()
            with patch.object(sys, "argv", args + ["--base", "a" * 40]), \
                    patch.object(build, "gate", return_value={}), \
                    patch.object(upgrade, "check", side_effect=RuntimeError("rollback failed")), \
                    self.assertRaisesRegex(RuntimeError, "rollback failed"):
                build.main()
            self.assertFalse(output.exists())

    def test_comparison_fails_closed(self):
        wrapper = ROOT / upgrade.WRAPPER
        for ref in ("", "HEAD", "main"):
            with self.assertRaises(ValueError):
                upgrade.check(ROOT, ref, wrapper)
        with patch.object(upgrade, "base_wrapper", return_value=wrapper):
            self.assertEqual(upgrade.check(ROOT, "a" * 40, wrapper)["status"], "unchanged")
            with tempfile.TemporaryDirectory() as tmp:
                changed = Path(tmp) / wrapper.name
                changed.with_suffix("").mkdir()
                manifest = wrapper.with_suffix("") / "gatekeeper.json"
                (changed.with_suffix("") / manifest.name).write_bytes(manifest.read_bytes())
                changed.write_text(wrapper.read_text() + '\nSHA256 = "different"\n')
                with self.assertRaisesRegex(ValueError, "digest"):
                    upgrade.check(ROOT, "a" * 40, changed)

    def test_upgrade_reads_the_base_wrapper_and_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / upgrade.WRAPPER
            path.parent.mkdir(parents=True)
            path.with_suffix("").mkdir()
            for target in (path, *(path.with_suffix("") / f for f in ("anyharness.patch", "LICENSE", "managed.py"))):
                target.write_text("base")
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()
            git("init", "-q")
            git("add", "skills")
            base = git("write-tree")
            path.write_text("working tree")
            previous = upgrade.base_wrapper(root, base, root / "previous")
            self.assertEqual(previous.read_text(), "base")
            self.assertEqual((previous.with_suffix("") / "anyharness.patch").read_text(), "base")

    def test_monitor_distinguishes_drift_from_lookup_failure(self):
        rows = [("same", "1.0.0", lambda: "1.0.0", pins.VERSION), ("changed", "1.0.0", lambda: "1.1.0", pins.VERSION),
                ("short", "1.0.0", lambda: "1", pins.VERSION)]
        log = io.StringIO()
        with patch.dict(os.environ, GITHUB_STEP_SUMMARY=os.devnull), redirect_stdout(log):
            with patch.object(pins, "checks", return_value=rows[:1]):
                self.assertEqual(pins.main(), 0)
            with patch.object(pins, "checks", return_value=rows[:2]):
                self.assertEqual(pins.main(), 0)
            with patch.object(pins, "checks", return_value=rows):
                self.assertEqual(pins.main(), 1)
        self.assertIn("Review update", log.getvalue())
        self.assertIn("Retry lookup", log.getvalue())

    def test_monitor_warns_when_the_repositories_hold_different_versions(self):
        """Matt, 2026-12-31: "pstack's weekly job warns on a difference between the repos"."""
        theirs = json.loads((ROOT / "toolchain.json").read_text())
        theirs["minimum"]["node"] = "20.0.0"
        theirs["pin"]["python-image"] = "3.11"
        theirs["pin"]["builds-only"] = "1.0"
        del theirs["pin"]["lean"]
        log = io.StringIO()
        with patch.object(pins, "urlopen", return_value=io.BytesIO(json.dumps(theirs).encode())) as fetch:
            rows = list(pins.builds_checks())
        fetch.assert_called_once()
        with patch.object(pins, "checks", return_value=rows), redirect_stdout(log), \
                patch.dict(os.environ, GITHUB_STEP_SUMMARY=os.devnull):
            self.assertEqual(pins.main(), 0)
        self.assertIn("PStack Builds python | 3.14 | 3.14 | Current", log.getvalue())
        self.assertNotIn("builds-only", log.getvalue())
        self.assertNotIn("PStack Builds lean", log.getvalue())
        warnings = [line for line in log.getvalue().splitlines() if line.startswith("::warning::")]
        self.assertEqual(len(warnings), 2, warnings)
        self.assertIn("PStack Builds node differs from upstream (24.11.0 -> 20.0.0)", warnings[0])
        self.assertIn("PStack Builds python-image differs from upstream (3.12 -> 3.11)", warnings[1])

    def test_monitor_reports_an_unreadable_companion_toolchain(self):
        log = io.StringIO()
        with patch.object(pins, "urlopen", side_effect=OSError("offline")):
            rows = list(pins.builds_checks())
        with patch.object(pins, "checks", return_value=rows), redirect_stdout(log), \
                patch.dict(os.environ, GITHUB_STEP_SUMMARY=os.devnull):
            self.assertEqual(pins.main(), 1)
        self.assertIn("PStack Builds toolchain lookup failed: offline", log.getvalue())

    def test_monitor_reports_a_truncated_response(self):
        log = io.StringIO()
        with patch.object(pins, "urlopen") as urlopen, redirect_stdout(log), \
                patch.dict(os.environ, GITHUB_STEP_SUMMARY=os.devnull):
            urlopen.return_value.__enter__.return_value.read.side_effect = IncompleteRead(b"{", 10)
            rows = list(pins.builds_checks())
            rows.append(("registry", "1.0.0", lambda: pins.latest("https://example.invalid"), pins.VERSION))
            with patch.object(pins, "checks", return_value=rows):
                self.assertEqual(pins.main(), 1)
        self.assertIn("| PStack Builds toolchain | toolchain.json | unknown | Retry lookup |", log.getvalue())
        self.assertIn("| registry | 1.0.0 | unknown | Retry lookup |", log.getvalue())

    def test_monitor_reports_a_malformed_companion_toolchain(self):
        for theirs in ([], {"minimum": [], "pin": {}}, {"minimum": {}, "pin": {"java": 25, "go": "1.25.0"}}):
            log = io.StringIO()
            with self.subTest(theirs=theirs), redirect_stdout(log), \
                    patch.dict(os.environ, GITHUB_STEP_SUMMARY=os.devnull):
                with patch.object(pins, "urlopen", return_value=io.BytesIO(json.dumps(theirs).encode())):
                    rows = list(pins.builds_checks())
                with patch.object(pins, "checks", return_value=rows):
                    self.assertEqual(pins.main(), 1)
                self.assertIn("lookup failed", log.getvalue())
                self.assertIn("| Dependency |", log.getvalue())

    def test_script_and_reference_changes_select_the_whole_skill_once(self):
        paths = b"skills/poteto-mode/scripts/example.py\0skills/poteto-mode/references/guide.md\0"
        with patch.object(subprocess, "check_output", return_value=paths):
            self.assertEqual(list(SCAN["changed_skills"]("0" * 40)), [Path("skills/poteto-mode")])

    def test_analyzer_failure_is_not_a_clean_scan(self):
        def failed_analyzer(args, **kwargs):
            report = args[args.index("--output") + 1]
            report.write_text('{"analyzers_used":["static_analyzer"],"analyzers_failed":["yara"],"findings":[]}')
            return subprocess.CompletedProcess(args, 0)

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "SKILL.md").write_text("# Example")
            with patch.object(subprocess, "run", side_effect=failed_analyzer), \
                    self.assertRaisesRegex(ValueError, "Incomplete"):
                SCAN["scan"](folder)

    def test_scan_rejects_linked_skills_and_nested_links_before_running(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run") as run:
            folder = Path(tmp) / "example"
            folder.mkdir()
            source = folder / "SKILL.md"
            source.write_text("# Example")
            linked = Path(tmp) / "alias"
            linked.symlink_to(folder, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "Inspect linked files"):
                SCAN["scan"](linked)
            scripts = folder / "scripts"
            scripts.mkdir()
            (scripts / "alias").symlink_to(source)
            with self.assertRaisesRegex(ValueError, "Inspect linked files"):
                SCAN["scan"](folder)
            run.assert_not_called()

    def test_scan_compares_occurrences_without_counting_line_movement(self):
        finding = dict(rule_id="example", severity="HIGH", title="review", file_path="tool.py", line_number=1)
        changes = [dict(finding, line_number=n) for n in (2, 8)]
        with redirect_stdout(io.StringIO()) as output:
            rows = list(SCAN["annotations"](Path("skills/test"), [finding], changes))
        self.assertEqual(len(rows), 2)
        self.assertEqual(output.getvalue().count("::warning"), 1)
        self.assertIn("file=skills/test/tool.py,line=8", output.getvalue())

    def test_patch_change_triggers_round_trip_even_if_revision_is_unchanged(self):
        wrapper = ROOT / upgrade.WRAPPER
        with tempfile.TemporaryDirectory() as tmp:
            prior = Path(tmp) / "old.py"
            prior.write_text(wrapper.read_text() + "\ndef prepare(archive): pass\n")
            prior.with_suffix("").mkdir()
            contract = json.loads((wrapper.with_suffix("") / "gatekeeper.json").read_bytes())
            contract["patch"]["sha256"] = "0" * 64
            contract["targets"] = {}
            (prior.with_suffix("") / "gatekeeper.json").write_text(json.dumps(contract))
            with patch.object(upgrade, "base_wrapper", return_value=prior), \
                    patch.object(build, "retained_source", return_value=Path(tmp) / "base.tar.gz"), \
                    patch.object(upgrade, "round_trip") as trip:
                result = upgrade.check(ROOT, "a" * 40, wrapper)
            trip.assert_called_once()
            self.assertNotEqual(result["previous_build"], result["candidate_build"])
