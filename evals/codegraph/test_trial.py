import unittest

from trial import KEY, grade, graph_query, score, summarize


class TrialTest(unittest.TestCase):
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
