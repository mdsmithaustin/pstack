import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("rebase_integrations.py")
spec = importlib.util.spec_from_file_location("integrations", SCRIPT)
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class Integrations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.old, self.new = self.root / "old", self.root / "new"
        self.old.mkdir()
        self.new.mkdir()
        self.source = "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\nten\n"
        (self.old / "pipeline").write_text(self.source)
        self.patch = self.root / "local.patch"
        self.patch.write_text("--- a/pipeline\n+++ b/pipeline\n@@ -2,0 +3 @@\n+private\n")

    def test_insertion_follows_original_code_and_patch_replays(self):
        candidate = "upstream\n" + self.source.replace("ten", "changed")
        (self.new / "pipeline").write_text(candidate)
        result = build.replay(self.old, self.new, self.patch)
        expected = candidate.replace("two\n", "two\nprivate\n")
        self.assertEqual((self.new / "pipeline").read_text(), expected)
        verify = self.root / "verify"
        verify.mkdir()
        (verify / "pipeline").write_text(candidate)
        build.git(verify, "apply", "--no-index", "--unidiff-zero", "-", input=result)
        self.assertEqual((verify / "pipeline").read_text(), expected)

    def test_conflicting_upstream_insert_holds(self):
        (self.new / "pipeline").write_text(self.source.replace("two\n", "two\nconflicting\n"))
        with self.assertRaises(subprocess.CalledProcessError):
            build.replay(self.old, self.new, self.patch)

    def test_drift_in_guard_or_notice_requires_attention(self):
        for text in ("missing", "one one"):
            self.patch.write_text(text)
            with self.assertRaises(ValueError):
                build.replace(self.patch, "one", "new")

    def test_no_partial_or_floating_inputs(self):
        for args in (["--revision", "a" * 40], ["--sha256", "b" * 64], ["--openui", "latest"],
                     ["--lavish", "^0.2.3"], ["--revision", "main", "--sha256", "b" * 64]):
            result = subprocess.run([sys.executable, SCRIPT, "--output", self.root / "result", *args],
                                    capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse((self.root / "result").exists())

    def test_failed_workshop_model_blocks_the_installed_build(self):
        # Exercise the real gate script without downloading packages or starting a browser.
        output = self.root / "result"
        for name, script in (
            ("mise", 'test "$*" = "exec -- npm ci --ignore-scripts --no-audit --no-fund" || exit 2'),
            ("npm", "exit 1"),
            ("node", 'test "$1" = journeys/check.mjs || exit 1\nexit 42'),
        ):
            tool = self.root / name
            tool.write_text("#!/bin/sh\n" + script + "\n")
            tool.chmod(0o755)
        env = dict(GITHUB_EVENT_NAME="workflow_dispatch", CHROME="unused",
                   PATH=str(self.root) + build.os.pathsep + build.os.environ["PATH"])
        with patch.dict(build.os.environ, env), patch.object(sys, "argv", [str(SCRIPT), "--output", str(output)]), \
                patch.object(build, "gate", return_value={}), self.assertRaises(subprocess.CalledProcessError) as error:
            build.main()
        self.assertEqual(error.exception.returncode, 42)
        self.assertFalse(output.exists())

    def test_failed_build_produces_no_candidate(self):
        output = self.root / "result"
        with patch.dict(build.os.environ, GITHUB_EVENT_NAME="workflow_dispatch"), patch.object(sys, "argv", [str(SCRIPT), "--output", str(output)]), \
                patch.object(build, "gate", return_value={}), patch.object(build, "workshop", side_effect=ValueError):
            with self.assertRaises(ValueError):
                build.main()
        self.assertFalse(output.exists())
