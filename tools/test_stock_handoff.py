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

    def test_inventory_is_evidence_only_when_complete_with_a_run(self):
        text = ('schema: branch-publication.v1\ninventory_complete: true\n'
                'newest_run_id: "ABC123"\nrun:\n  status: completed\n')
        self.assertEqual(inventory(text), ("ABC123", "completed"))
        for invalid in (text.replace("true", "false"), text.replace('"ABC123"', "null"),
                        text.replace("  status:", "status:")):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                inventory(invalid)
