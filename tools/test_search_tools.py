import importlib.util
import json
import os
from pathlib import Path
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
            self.assertEqual(json.loads(result.stdout), dict.fromkeys(("rg", "ast-grep", "semgrep", "gitnexus"), "missing"))
            self.assertEqual(list(Path(cwd).iterdir()), [])

    def test_default_does_not_run_gitnexus_even_when_present(self):
        with patch.object(search.shutil, "which", side_effect=lambda tool: tool == "gitnexus"), \
             patch.object(search, "run") as run, patch("builtins.print") as output:
            with patch.object(sys, "argv", [str(SCRIPT)]):
                search.main()
            run.assert_not_called()
            self.assertIn("untested", json.loads(output.call_args.args[0])["gitnexus"])

    def test_real_matches_required_and_failures_independent(self):
        with patch.object(search.shutil, "which", return_value=True), patch.object(
            search, "run", side_effect=["return read_invoice(42)\n", "not json", '{"errors":[],"results":[],"paths":{"skipped":[]}}']
        ):
            results = search.basic_checks()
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

    def test_sample_is_private_and_delegate_only_queries_a_current_graph(self):
        direct = {"relationType": "CALLS", "name": "print_receipt", "filePath": "lookup.py"}
        impact = {"target": {"name": "read_invoice", "filePath": "lookup.py"}, "byDepth": {"1": [direct]}}
        hits = {"definitions": [{"name": "read_invoice", "filePath": "lookup.py"}]}
        calls = []
        execute = search.run

        def fake(root, command, env):
            self.assertEqual(root, directory / "example")
            self.assertEqual(env["GITNEXUS_HOME"], str(directory / "registry"))
            self.assertNotIn("GITNEXUS_STORAGE_PATH", env)
            self.assertNotIn("GITNEXUS_STORAGE_ROOT", env)
            self.assertEqual(env["GITNEXUS_LBUG_EXTENSION_INSTALL"], "load-only")
            self.assertEqual(env["GITNEXUS_CONTENT_RETENTION"], "none")
            self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
            self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
            if command[0] == "git":
                return execute(root, command, env)
            calls.append(command[1])
            if command[1] == "analyze":
                self.assertEqual(command[2:], ["--index-only"])
                self.assertEqual(execute(root, ["git", "ls-files"], env).strip(), "lookup.py")
                (root / ".gitnexus").mkdir()
                return ""
            if command[1] == "status":
                self.assertIn("--json", command)
                return json.dumps(status)
            if command[1] == "impact":
                self.assertEqual(command[2:], ["read_invoice", "--file", "lookup.py", "--depth", "8", "--include-tests"])
                return json.dumps(impact)
            self.assertEqual(command[1], "query")
            return json.dumps(hits)

        with tempfile.TemporaryDirectory() as tmp, patch.object(search, "run", fake), \
             patch.dict(os.environ, GITNEXUS_STORAGE_PATH="real", GITNEXUS_STORAGE_ROOT="shared"):
            directory = Path(tmp)
            status = {"repository": str(directory / "example"), "branch": "sample", "status": "stale"}
            first = search.gitnexus(directory, True)
            self.assertIn("degraded", first["status"])
            self.assertEqual(first["graph"], "untested")
            self.assertEqual(calls, ["analyze", "status"])
            root = directory / "example"
            git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            head = execute(root, ["git", "rev-parse", "HEAD"], git_env).strip()
            status.update(status="up-to-date", index={"commit": head}, current={"commit": head},
                          contentDrift={"status": "current"})
            self.assertEqual(search.gitnexus(directory, False), dict.fromkeys(("status", "graph", "full_text"), "working"))
            hits["partial"] = True
            degraded = search.gitnexus(directory, False)
            self.assertEqual(degraded["graph"], "working")
            self.assertIn("degraded", degraded["full_text"])
            del hits["partial"]
            direct["relationType"] = "IMPORTS"
            invalid = search.gitnexus(directory, False)
            self.assertIn("degraded", invalid["graph"])
            self.assertEqual(invalid["full_text"], "working")
            for key, value in (("repository", tmp), ("branch", "other"), ("index", {"commit": "other"}),
                               ("contentDrift", {"status": "changed"})):
                with self.subTest(key=key), patch.dict(status, {key: value}):
                    calls.clear()
                    self.assertIn("degraded", search.gitnexus(directory, False)["status"])
                    self.assertEqual(calls, ["status"])

    def test_bad_sample_does_not_fall_back_to_a_registered_project(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(search, "run") as run:
            with self.assertRaises(search.ProbeError):
                search.gitnexus(Path(tmp), False)
            run.assert_not_called()
