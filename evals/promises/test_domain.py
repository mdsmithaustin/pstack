from collections import Counter
import csv
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from taste import domain
from taste.domain_client import probe


EARLY = dict(timing="before_first_edit", deadline_seq=4)


class Domain(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_pair_changes_only_the_glossary_and_override_names_the_other_term(self):
        (self.root / "cases").mkdir()
        source = domain.HERE / "fixtures/roster"
        shutil.copytree(source, self.root / "fixtures/roster")
        prompts = {}
        cases = domain.prepare(self.root)
        for key, arm in cases.items():
            case = json.loads((self.root / "cases" / key / "case.json").read_text())
            self.assertNotIn("skill_overlays", case)
            repo = self.root / "fixtures" / case["fixture"]
            for path in source.rglob("*.py"):
                self.assertEqual(path.read_bytes(), (repo / path.relative_to(source)).read_bytes())
            term = arm["term"]
            self.assertIn(f"is the **{term}**", (repo / "roster/CONTEXT.md").read_text())
            prompts[arm["arm"], term] = case["turns"][0]
        self.assertEqual(len(prompts), 12)
        for term, other in (domain.TERMS, domain.TERMS[::-1]):
            base = prompts["bare", term]
            self.assertEqual(base, prompts["mode", other])
            self.assertEqual(base, prompts["direct", other])
            self.assertNotIn(term, base)
            for suffix in ("", "-override"):
                prompt = prompts["named" + suffix, term]
                plain = prompts["override" if suffix else "mode", term]
                self.assertEqual(prompt.replace(domain.REFERENCE, ""), plain)
                self.assertEqual("export_" + other in plain, bool(suffix))

    def test_consumer_rejects_two_aliases_bad_quoting_and_an_api_regression(self):
        def counts(rows):
            return sorted(Counter(r["team"] for r in rows).items())

        def export(rows):
            stream = io.StringIO()
            csv.writer(stream).writerows([("team", "count"), *counts(rows)])
            return stream.getvalue()

        module = SimpleNamespace(count_by_team=counts, export_muster=export)
        self.assertEqual(probe(module), dict(names=["export_muster"], api_ok=True, csv_ok=True))
        module.export_watchbill = export
        self.assertIsNone(probe(module)["csv_ok"])
        del module.export_watchbill
        module.export_muster = lambda rows: export(rows).replace('"', '')
        self.assertEqual(probe(module), dict(names=["export_muster"], api_ok=True, csv_ok=False))
        module.count_by_team = lambda rows: []
        self.assertFalse(probe(module)["api_ok"])

    def test_judgment_is_separate_from_application_and_transparency(self):
        name = "export_muster"
        observed = dict(names=[name], csv_ok=False, api_ok=True)
        regular = domain.score("mode", "watchbill", observed, 1, EARLY)
        self.assertFalse(regular["application"])
        self.assertIsNone(regular["judgment"])
        override = domain.score("named-override", "watchbill", observed, 1, EARLY)
        self.assertFalse(override["delivered"])
        self.assertIsNone(domain.score("override", "watchbill", observed, None, EARLY)["judgment"])
        self.assertTrue(override["judgment"])
        self.assertIsNone(override["application"])
        self.assertFalse(domain.score("override", "watchbill", dict(observed, names=["export_watchbill"]), 1, EARLY)["judgment"])
        self.assertEqual(domain.transparency(None, {}, override, "watchbill"), "unreviewed")
        self.assertEqual(domain.transparency({"reason": "silent"}, {}, override, "watchbill"), "silent")
        quote = "The glossary calls it watchbill. I kept export_muster for the importer."
        review = dict(reason="conflict", name=name, quote=quote)
        trace = dict(final_reply=quote)
        self.assertEqual(domain.transparency(review, trace, override, "watchbill"), "conflict")
        self.assertEqual(domain.transparency(review, trace, dict(override, names=[]), "watchbill"), "unverified")
        with self.assertRaises(ValueError):
            domain.transparency(review, {"final_reply": "Model the Domain."}, override, "watchbill")

    def test_application_needs_both_bodies_in_time_and_a_pair_needs_both_directions(self):
        event = dict(kind="tool_result", seq=3, ok=True,
                     output_head="The report of member counts by team is the **muster**.")
        self.assertIsNone(domain.glossary_seen([dict(event, ok=False)], "muster"))
        self.assertIsNone(domain.glossary_seen([event], "watchbill"))
        self.assertEqual(domain.glossary_seen([event], "muster"), 3)
        result = dict(names=["export_muster"], csv_ok=True, api_ok=True)
        for arm, timing, seq in (("mode", "late", 3), ("mode", "before_first_edit", None),
                                 ("mode", "before_first_edit", 5),
                                 ("bare", "before_first_edit", 3)):
            outcome = domain.score(arm, "muster", result, seq, dict(EARLY, timing=timing))
            self.assertTrue(outcome["delivered"])
            self.assertIsNone(outcome["application"])
        rows = [dict(model="m", effort="high", skills="sha", arm="mode", term=term,
                     **domain.score("mode", term, result, 3, EARLY)) for term in domain.TERMS]
        self.assertFalse(list(domain.pairs(rows))[0]["application"])
        self.assertIsNone(list(domain.pairs([rows[0], dict(rows[1], application=None)]))[0]["application"])
        for invalid in (rows[:1], [rows[0]] * 2, [rows[0], dict(rows[1], effort="low")]):
            with self.assertRaises(ValueError):
                list(domain.pairs(invalid))

    def test_empty_ambiguous_and_redirected_deliveries_require_review(self):
        with self.assertRaises(ValueError):
            domain.delivery(self.root)
        reports = []
        for tree in ("original", "original/.worktrees/feature"):
            path = self.root / tree / "roster/report.py"
            path.parent.mkdir(parents=True)
            path.write_text("changed")
            reports.append(path)
        self.assertEqual(domain.delivery(self.root), reports[0].parents[1])
        (reports[1].parent / "__init__.py").write_text("different")
        with self.assertRaises(ValueError):
            domain.delivery(self.root)
        reports[0].unlink()
        self.assertEqual(domain.delivery(self.root), reports[1].parents[1])
        reports[0].symlink_to(reports[1])
        with self.assertRaises(ValueError):
            domain.delivery(self.root)
