import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from check_stock_handoff import docker_probe, inventory


class StockHandoff(unittest.TestCase):
    def test_corrupt_archive_stops_before_invoking_build_or_container(self):
        script = Path(__file__).resolve().with_name("check_stock_handoff.py")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "invalid.tar.gz"
            archive.write_bytes(b"not the pinned archive")
            marker = root / "invoked"
            for name in ("go", "docker"):
                exe = root / name
                exe.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
                exe.chmod(0o700)
            run = subprocess.run([sys.executable, "-IB", script, "--archive", archive],
                                 env=dict(os.environ, PATH=f"{root}:/usr/bin:/bin"),
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
            self.assertIn("Unexpected no-mistakes source digest", run.stderr)
            self.assertFalse(marker.exists())

    def test_container_failure_is_not_a_blocker_receipt(self):
        with patch("check_stock_handoff.subprocess.run") as run:
            run.return_value.returncode = 125
            with self.assertRaisesRegex(RuntimeError, "did not complete"):
                docker_probe(Path("/tmp/bundle"))
            run.return_value.returncode = 10
            self.assertEqual(docker_probe(Path("/tmp/bundle")), 1)
            argv = run.call_args.args[0]
            self.assertEqual(argv[argv.index("--network") + 1], "none")
            self.assertEqual(argv[argv.index("--mount") + 1],
                             "type=bind,source=/tmp/bundle,target=/fixture,readonly")
            self.assertIn("--pull=never", argv)
            self.assertIn("-i", argv)

    def test_inventory_binds_selected_run_and_history_to_submission(self):
        fixture = Path(__file__).parent / "testdata/gate-exception/status-branch-form.txt"
        text = fixture.read_text()
        repo = "fbee15f974d9"
        branch = "cand/completion-authorization"
        head = "b67dcd5ec887353798113afdbb729a9b151f4c72"
        newest = "01M7691M1B7DEPXRZS080M0Y6Y"
        prior = "01M765RYME5ER1DPQ5P46SFG6R"
        self.assertEqual(inventory(text, repo, branch, head), (newest, "running"))
        text = text.replace(",cancelled,null", ",completed,null", 1)
        self.assertEqual(inventory(text, repo, branch, head, prior), (newest, "running"))
        completed = text.replace("status: running", "status: completed").replace(",running,ci", ",completed,null")
        self.assertEqual(inventory(completed, repo, branch, head), (newest, "completed"))
        for invalid in (
            completed.replace(newest, "ABC123", 1),
            text.replace("branch-publication.v1", "branch-publication.v2"),
            text.replace("inventory_complete: true", "inventory_complete: false"),
            text.replace("inventory_complete: true", "inventory_complete: false\ninventory_complete: true"),
            text.replace(repo, "other"),
            text.replace(branch, "other"),
            text.replace(repo, "other", 1),
            text.replace(branch, "other", 1),
            text.replace(newest, "ABC123", 1),
            text.replace("  id:", "  id: \"ABC123\"\n  id:"),
            text.replace("  status: running", "  status: completed"),
            text.replace("  status: running", "  status: completed\n  status: running"),
            text.replace("  head_sha: " + head, "  head_sha: " + "a" * 40),
            text.replace("runs[5]", "runs[4]"),
            text.replace(prior, "ABC123").replace("outcome: null", "outcome: " + prior),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                inventory(invalid, repo, branch, head, prior)
