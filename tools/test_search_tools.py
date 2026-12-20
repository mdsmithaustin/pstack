import importlib.util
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


SCRIPT = Path(__file__).resolve().parents[1] / "skills/setup-pstack/scripts/check-search.py"
spec = importlib.util.spec_from_file_location("check_search", SCRIPT)
search = importlib.util.module_from_spec(spec)
spec.loader.exec_module(search)


class SearchTools(unittest.TestCase):
    def test_empty_path_needs_no_installs_or_writes(self):
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run([sys.executable, "-IB", SCRIPT], cwd=cwd, env=dict(os.environ, PATH=cwd),
                                    capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout), dict.fromkeys(("rg", "ast-grep", "semgrep"), "missing"))
            self.assertEqual(list(Path(cwd).iterdir()), [])

    def test_only_supported_search_tools_run_when_every_tool_is_available(self):
        with (
            patch.object(sys, "argv", [str(SCRIPT)]),
            patch("shutil.which", return_value=True),
            patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "")) as run,
            patch.object(sys, "stdout", new_callable=io.StringIO) as output,
        ):
            runpy.run_path(str(SCRIPT), run_name="__main__")
        expected = {"rg", "ast-grep", "semgrep"}
        self.assertCountEqual([call.args[0][0] for call in run.call_args_list], expected)
        self.assertEqual(set(json.loads(output.getvalue())), expected)

    def test_real_matches_required_and_failures_independent(self):
        with patch.object(search.shutil, "which", return_value=True), patch.object(
            search, "run", side_effect=["return read_invoice(42)\n", "not json", '{"errors":[],"results":[],"paths":{"skipped":[]}}']
        ):
            results = search.basic_checks()
        self.assertEqual(set(results), {"rg", "ast-grep", "semgrep"})
        self.assertEqual(results["rg"], "working")
        self.assertIn("degraded", results["ast-grep"])
        self.assertEqual(results["semgrep"], "degraded: expected match missing")

    def test_semgrep_matches_and_no_metrics(self):
        hit = {"path": search.SAMPLE.name}
        result = {"errors": [], "results": [hit], "paths": {"skipped": []}}
        with patch.object(search, "run", return_value=json.dumps(result)) as run:
            self.assertTrue(search.semgrep())
        _, command, env = run.call_args.args
        self.assertIn("--metrics=off", command)
        self.assertIn("--disable-version-check", command)
        self.assertEqual(env["SEMGREP_LOG_FILE"], os.devnull)
        self.assertIn("--verbose", command)
        self.assertTrue(Path(command[command.index("--config") + 1]).is_file())
        result["paths"]["skipped"].append({"path": search.SAMPLE.name})
        with patch.object(search, "run", return_value=json.dumps(result)):
            self.assertIn("degraded", search.check(search.semgrep))

    def test_sandbox_and_timeout_failures_do_not_echo_the_environment(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "private: permission denied")):
            result = search.check(search.semgrep)
        self.assertIn("sandbox", result)
        self.assertNotIn("private", result)
        with patch.object(search, "run", side_effect=subprocess.TimeoutExpired("rg", 60)):
            self.assertIn("timed out", search.check(search.ripgrep))
