import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from trial import KEY, grade, graph_query, report, score, summarize, trial


class TrialTest(unittest.TestCase):
    def test_serial_pairs_and_offline_replay(self):
        sessions = []

        def command(cwd, binary, action, *args, **kwargs):
            if action == "--version":
                return "1.6.7"
            if action == "ls-tree":
                files = {f"src/{site.split(':')[0]}" for sites in KEY.values() for site in sites}
                return "\n".join(file for file in files if file.startswith(args[-1] + "/"))
            if action == "show":
                return "\n" * 1900
            if action == "callers":
                return json.dumps(dict(symbol=args[0], callers=[]))
            self.assertEqual(action, "init")
            return ""

        def session(args, *, stdout, **kwargs):
            answer = args[args.index("-o") + 1]
            sessions.append(answer.stem)
            answer.write_text("[]")
            stdout.write('{"type":"turn.completed","usage":{"input_tokens":1}}\n')

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("trial.command", command),
            patch("trial.subprocess.run", session),
            redirect_stdout(io.StringIO()),
        ):
            root = Path(directory)
            out = root / "results"
            trial(root, out, root / "codegraph")
            with redirect_stdout(io.StringIO()) as output:
                report(out)
            self.assertEqual(json.loads(output.getvalue())["decision"], "stop")

        source_first = ["0-source", "0-graph", "1-graph", "1-source", "2-source", "2-graph"]
        graph_first = ["0-graph", "0-source", "1-source", "1-graph", "2-graph", "2-source"]
        expected = []
        for case in range(0, 20, 2):
            expected.extend(f"{case:02}-{suffix}" for suffix in source_first)
            expected.extend(f"{case + 1:02}-{suffix}" for suffix in graph_first)
        self.assertEqual(sessions, expected)

    def test_only_distinct_verified_calls_count(self):
        answer = '["api.py:1","api.py","payments.py:1","api.py:6","api.py:6"]'
        self.assertEqual(
            score(answer, KEY["payments.py:charge"]),
            {
                "correct": ["api.py:6"],
                "missing": ["api.py:11"],
                "wrong": ["api.py", "api.py:1", "payments.py:1"],
            },
        )

    def test_invalid_success_output(self):
        with self.assertRaises(ValueError):
            graph_query("No references", "worker")
        with self.assertRaises(ValueError):
            score("[]\nNo references", set())

    def test_malformed_answer_cannot_pass_an_empty_case(self):
        self.assertTrue(grade('[{"path":"api.py","line":20}]', set())["wrong"])

    def test_empty_answer_on_deleted_caller(self):
        self.assertEqual(
            score("[]", KEY["payments.py:expire"]), dict(correct=[], wrong=[], missing=[])
        )

    def test_decision(self):
        rows = {}
        for task in KEY:
            for repeat in range(3):
                for arm in ("source", "graph"):
                    rows[task, repeat, arm] = dict(
                        seconds=10, tokens=100, correct=list(KEY[task]), wrong=[], missing=[]
                    )
        cold = dict(click=60, flask=1, demo=2)
        self.assertEqual(summarize(rows, cold)["decision"], "stop")
        for task in ("api.py:undo", "api.py:pay"):
            for repeat in range(3):
                rows[task, repeat, "source"].update(correct=[], missing=list(KEY[task]))
        self.assertEqual(summarize(rows, cold)["decision"], "go")
        self.assertEqual(summarize(rows, dict(cold, click=61))["decision"], "stop")
        rows["payments.py:expire", 0, "graph"]["wrong"] = ["legacy.py:3"]
        self.assertEqual(summarize(rows, cold)["decision"], "stop")
        rows["payments.py:expire", 0, "graph"]["wrong"] = []
        rows["payments.py:settle", 0, "graph"].update(correct=[], missing=["jobs.py:7"])
        self.assertEqual(summarize(rows, cold)["decision"], "stop")
        rows["payments.py:settle", 0, "graph"].update(correct=["jobs.py:7"], missing=[])
        for metric, expensive in (("tokens", 111), ("seconds", 11.1)):
            for (_, _, arm), row in rows.items():
                if arm == "graph":
                    row.update(seconds=11, tokens=110)
                    row[metric] = expensive
            self.assertEqual(summarize(rows, cold)["decision"], "stop")
