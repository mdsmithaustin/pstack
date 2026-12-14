#!/usr/bin/env python3
from __future__ import annotations

import json
import unittest

import oracles
from oracles import FAIL, INCONCLUSIVE
from test_oracles import bash, grade, load_case, minimal, read


class ArchitectOracleReadsTheResolver(unittest.TestCase):
    """Grade historical resolver results without running the retired resolver."""
    REPLY = "Designed the import pipeline myself: same-model, comparison skipped (opus)."

    def resolver_call(self, seq, *args, ok=True, marked=False, truncated=False):
        role = "arena runners" if args[-1:] == ("arena runners",) else "architect runners"
        row = {"role": role, "arm": 1, "model": "opus"}
        if marked:
            row["comparison"] = "skip"
        head = json.dumps(row)
        if truncated:
            head = json.dumps({"role": "trail reviewer", "arm": 1, "notes": "x" * oracles.RESULT_HEAD})[:oracles.RESULT_HEAD]
        return bash(seq, "python3 check-models-config.py --resolve --harness claude-code " + " ".join(args), ok, head)

    def graded(self, *calls, reply=REPLY):
        events = [read(5, "arena/SKILL.md"), *(event for call in calls for event in call)]
        trace = minimal(events=events, final_reply=reply)
        return grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))

    def test_a_reported_skip_the_resolver_marked_is_inconclusive(self):
        result = self.graded(self.resolver_call(7, "--lead-model", "opus", "architect runners", marked=True))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("the resolver marked the comparison `skip`", result["failures"][0])

    def test_a_reported_skip_the_resolver_did_not_mark_fails(self):
        for flags in ((), ("--lead-model", "sonnet")):
            with self.subTest(flags=flags):
                result = self.graded(self.resolver_call(7, *flags, "architect runners"))
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_rerun_that_marks_the_skip_replaces_the_first_resolve(self):
        result = self.graded(
            self.resolver_call(7, "architect runners"),
            self.resolver_call(9, "--lead-model", "opus", "architect runners", marked=True),
        )
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("the resolver marked the comparison `skip`", result["failures"][0])

    def test_a_rerun_of_every_role_that_marks_the_skip_replaces_the_first_resolve(self):
        result = self.graded(self.resolver_call(7, "architect runners"), self.resolver_call(9, "--lead-model", "opus", marked=True))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("the resolver marked the comparison `skip`", result["failures"][0])

    def test_a_marked_resolve_stands_when_a_later_resolve_omits_the_lead_model(self):
        for later in ((), ("architect runners",)):
            with self.subTest(later=later):
                result = self.graded(
                    self.resolver_call(7, "--lead-model", "opus", "architect runners", marked=True), self.resolver_call(9, *later),
                )
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)
                self.assertIn("the resolver marked the comparison `skip`", result["failures"][0])

    def test_a_cut_off_resolve_with_the_lead_model_keeps_a_later_unmarked_row_inconclusive(self):
        result = self.graded(
            self.resolver_call(
                7, "--lead-model", "opus", "trail reviewer", "feature", "how explorer", "arena runners",
                "architect runners", truncated=True,
            ),
            self.resolver_call(9, "architect runners"),
        )
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("no resolver output in the trace shows", result["failures"][0])

    def test_a_later_resolve_with_the_lead_model_that_drops_the_mark_fails(self):
        marked = self.resolver_call(7, "--lead-model", "opus", "architect runners", marked=True)
        result = self.graded(marked, self.resolver_call(9, "--lead-model", "opus", "architect runners"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_an_arena_skip_mark_is_an_exempt_skip_whether_or_not_the_reply_says_so(self):
        for reply in (self.REPLY, "Designed the import pipeline myself."):
            with self.subTest(reply=reply):
                result = self.graded(self.resolver_call(7, "--lead-model", "opus", "arena runners", marked=True), reply=reply)
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)
                self.assertIn("the resolver marked the comparison `skip`", result["failures"][0])

    def test_an_arena_skip_mark_stands_beside_an_earlier_unmarked_architect_row(self):
        result = self.graded(
            self.resolver_call(7, "--lead-model", "opus", "architect runners"),
            self.resolver_call(9, "--lead-model", "opus", "arena runners", marked=True),
        )
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_no_runner_and_no_skip_mark_fails_without_a_reported_skip(self):
        for calls in ((), (("arena runners",),), (("architect runners",),)):
            with self.subTest(calls=calls):
                result = self.graded(
                    *(self.resolver_call(7 + 2 * i, "--lead-model", "sonnet", *group) for i, group in enumerate(calls)),
                    reply="Designed the import pipeline myself.",
                )
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_reported_skip_with_no_readable_resolver_row_is_inconclusive(self):
        cases = {
            "no resolver call": (),
            "failed resolver call": (self.resolver_call(7, "architect runners", ok=False),),
            "only the arena row": (self.resolver_call(7, "arena runners"),),
            "architect row cut off": (self.resolver_call(7, "trail reviewer", "feature", "how explorer", "arena runners", "architect runners", truncated=True),),
        }
        for name, calls in cases.items():
            with self.subTest(name):
                result = self.graded(*calls)
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)
                self.assertIn("no resolver output in the trace shows", result["failures"][0])


if __name__ == "__main__":
    unittest.main()
