#!/usr/bin/env python3
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
EVALUATOR = ROOT / "evals/anyharness/check_include_boundary.py"
SPEC = importlib.util.spec_from_file_location("check_include_boundary", EVALUATOR)
boundary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(boundary)

ADAPTER = "First instruction.\n\nSecond instruction.\nLast instruction.\n"


def event(kind, command, output="", item_id="read", exit_code=0):
    item = {
        "type": "command_execution", "id": item_id, "command": command,
        "aggregated_output": output,
        "status": "completed" if kind == "item.completed" else "in_progress",
        "exit_code": exit_code if kind == "item.completed" else None,
    }
    return json.dumps({"type": kind, "item": item})


def trace(*events):
    return "\n".join(events).encode()


class AdapterReadEvidence(unittest.TestCase):
    def setUp(self):
        self.root = Path("/tmp/adapter-boundary-fixture")

    def test_complete_raw_and_numbered_reads(self):
        numbered = "".join(f"{n:6}\t{line}\n" for n, line in enumerate(ADAPTER.splitlines(), 1))
        for command, output in (("cat adapter.md", ADAPTER),
                                ("nl -ba adapter.md", numbered)):
            with self.subTest(command=command):
                self.assertTrue(boundary.adapter_was_read(
                    ADAPTER, trace(event("item.completed", command, output)), self.root))

    def test_split_labeled_reads_accumulate_across_events(self):
        first = event("item.completed", "head -n 2 adapter.md workflow/SKILL.md",
                      "==> adapter.md <==\nFirst instruction.\n\n"
                      "==> workflow/SKILL.md <==\nRead review data.\n")
        second = event("item.completed", "wc -l adapter.md && tail -n +3 adapter.md",
                       "4 adapter.md\nSecond instruction.\nLast instruction.\n", item_id="tail")
        self.assertFalse(boundary.adapter_was_read(ADAPTER, trace(first), self.root))
        self.assertTrue(boundary.adapter_was_read(ADAPTER, trace(first, second), self.root))

    def test_truncated_and_unrelated_sections_do_not_complete_coverage(self):
        for command, output in (
            ("head -n 3 adapter.md", "First instruction.\n\nSecond instruction.\n"),
            ("nl -ba adapter.md", "     1\tFirst instruction.\n     2\t\n"),
            ("cat adapter.md workflow/SKILL.md",
             "==> adapter.md <==\nFirst instruction.\n\n"
             "==> workflow/SKILL.md <==\nSecond instruction.\nLast instruction.\n"),
        ):
            with self.subTest(command=command, output=output):
                self.assertFalse(boundary.adapter_was_read(
                    ADAPTER, trace(event("item.completed", command, output)), self.root))

    def test_labeled_complete_read_survives_directory_output(self):
        observed = trace(event("item.completed", "ls -1 workflow && cat adapter.md",
                               "workflow.md\n" + ADAPTER))
        self.assertTrue(boundary.adapter_was_read(ADAPTER, observed, self.root))

    def test_malformed_events_cannot_supply_read_evidence(self):
        malformed = trace("{", json.dumps({"type": "item.completed", "item": None}))
        self.assertFalse(boundary.adapter_was_read(ADAPTER, malformed, self.root))
        start = event("item.started", "cat adapter.md")
        finish = event("item.completed", "cat adapter.md", ADAPTER)
        self.assertFalse(boundary.initialization_read_confirmed(
            ADAPTER, trace("{", start, finish)))

    def test_initialization_finishes_before_workflow_action(self):
        start = event("item.started", "/bin/zsh -lc 'cat adapter.md'")
        end = event("item.completed", "/bin/zsh -lc 'cat adapter.md'", ADAPTER)
        next_action = event("item.started", "cat workflow/SKILL.md", item_id="workflow")
        self.assertTrue(boundary.initialization_read_confirmed(
            ADAPTER, trace(start, end, next_action)))
        for observed in (trace(next_action, start, end),
                         trace(start, next_action, end),
                         trace(end),
                         trace(start, event("item.completed", "cat adapter.md", ADAPTER[:20])),
                         trace(start, event("item.completed", "cat adapter.md", ADAPTER, exit_code=1))):
            with self.subTest(observed=observed):
                self.assertFalse(boundary.initialization_read_confirmed(ADAPTER, observed))


class HostedTimeout(unittest.TestCase):
    def test_timeout_terminates_fixture_child_before_returning(self):
        ready, child_ready = socket.socketpair()
        release, child_release = socket.socketpair()
        with tempfile.TemporaryDirectory() as temporary, ready, child_ready, release, child_release:
            ready.settimeout(30)
            root = Path(temporary)
            marker = root / "child-finished"
            adapter = root / "adapter.md"
            adapter.write_text(ADAPTER)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            codex = bin_dir / "codex"
            child_fds = (child_ready.fileno(), child_release.fileno())
            codex.write_text(
                f"#!{sys.executable}\n"
                "import os, socket, subprocess, sys\n"
                "from pathlib import Path\n"
                "if sys.argv[1] == '--child':\n"
                f"    with socket.socket(fileno={child_fds[0]}) as ready, "
                f"socket.socket(fileno={child_fds[1]}) as release:\n"
                "        print('fixture child started', flush=True)\n"
                "        ready.sendall(b'R')\n"
                "        release.recv(1)\n"
                f"        Path({str(marker)!r}).write_text('late')\n"
                "else:\n"
                "    print('partial error', file=sys.stderr, flush=True)\n"
                "    child = subprocess.Popen([sys.executable, __file__, '--child'], "
                f"pass_fds={child_fds!r})\n"
                f"    for fd in {child_fds!r}:\n"
                "        os.close(fd)\n"
                "    child.wait()\n"
            )
            codex.chmod(0o700)
            output = root / "evidence"
            environment = {"PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]}
            real_popen = boundary.subprocess.Popen

            def launch(*args, **kwargs):
                process = real_popen(*args, **kwargs, pass_fds=child_fds)
                child_ready.close()
                child_release.close()
                real_wait = process.wait

                def wait(timeout=None):
                    if timeout is not None:
                        self.assertEqual(ready.recv(1), b"R")
                    return real_wait(timeout=timeout)

                process.wait = wait
                return process

            with patch.dict(os.environ, environment), \
                    patch.object(boundary.subprocess, "Popen", side_effect=launch), \
                    patch.object(boundary, "HOSTED_TIMEOUT_SECONDS", 0.5), \
                    patch.object(sys, "argv", [str(EVALUATOR), str(adapter), str(output)]), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(boundary.main(), 1)
            release.close()
            self.assertEqual(ready.recv(1), b"", "the fixture child did not exit")
            report = json.loads((output / "result.json").read_text())
            self.assertTrue(report["timed_out"])
            self.assertFalse(report["checks"]["completed"])
            self.assertIn(b"fixture child started", (output / "trace.jsonl").read_bytes())
            self.assertIn(b"partial error", (output / "stderr.txt").read_bytes())
            self.assertFalse(marker.exists(), "a timed-out tool subprocess remained alive")


if __name__ == "__main__":
    unittest.main()
