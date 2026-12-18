"""Set PSTACK_REPLAY=1 to run the pinned offline Docker controls as well."""
import difflib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import erosion
import erosion_replay as replay
import oracles
import writer_evidence as evidence
from harnesses import claude_code, codex

ROOT = Path("/workspace")
SKILLS = ROOT / ".agents/skills"
FILE = "roster/report.py"


def call(tool, args, ok=True):
    return [{"kind": "tool_call", "name": tool, "input": args},
            {"kind": "tool_result", "name": tool, "ok": ok, "output_head": "contents"}]


def read(book="refactoring", ok=True):
    events = call("Read", {"file_path": f"{SKILLS}/poteto-mode/playbooks/{book}.md"}, ok)
    path = evidence.BOOKS / f"{book}.md"
    if path.is_file():
        events[-1]["output_head"] = path.read_text()[:400]
    return events


def write(text, path=FILE):
    return call("Write", {"file_path": str(ROOT / path), "content": text})


def trace(events):
    return {"cwd": str(ROOT), "exit_code": 0, "events": [dict(e, seq=i) for i, e in enumerate(events)]}


class Attribution(unittest.TestCase):
    def grade(self, events):
        return evidence.attribute({FILE: "old"}, {FILE: "new"}, {"lead": trace(events)}, SKILLS)

    def test_playbooks_are_discovered_from_the_branch(self):
        books = oracles.all_playbooks(oracles.ROOT / "skills")
        self.assertIn("refactoring", books)
        for book in books:
            with self.subTest(book=book):
                self.assertEqual(self.grade(read(book) + write("new"))["playbook"], book)

    def test_claims_failed_operations_and_unrelated_artifacts_never_establish_a_writer(self):
        for events in [
            [{"kind": "text", "text": "I followed refactoring"}] + write("new"),
            read(ok=False) + write("new"), read()[:1] + write("new"), write("new") + read(),
            read() + write("other"), read() + write("new")[:1], read() + write("new", "other/report.py"),
            read("made-up") + write("new"),
            call("Read", {"file_path": f"{SKILLS}/poteto-mode/playbooks/feature.md"}) + write("new"),
            read() + call("Bash", {"command": f"cat {SKILLS}/poteto-mode/playbooks/feature.md | head"}) + write("new"),
            call("Read", {"file_path": "/tmp/skills/poteto-mode/playbooks/feature.md"}) + write("new"),
            call("Bash", {"command": f"echo cat {SKILLS}/poteto-mode/playbooks/feature.md"}) + write("new"),
            read("feature") + read() + write("new"),
            read() + write("middle") + read("feature") + write("new"),
        ]:
            with self.subTest(events=events):
                self.assertIsNone(self.grade(events)["playbook"])

    def test_truncated_rollout_never_becomes_a_completed_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rollout-one.jsonl"
            path.write_text(json.dumps({"type": "session_meta", "payload": {"id": "a", "cwd": str(ROOT)}}))
            result = evidence.attribute({}, {FILE: "new"}, evidence.codex_sessions(path.parent), SKILLS)
            self.assertEqual(result["status"], "incomplete")

    def test_child_does_not_inherit_parent_read(self):
        parent = trace(read("feature"))
        parent["spawns"] = [{"seq": 3, "x_thread_id": "child"}]
        child = dict(trace(write("new")), parent="parent")
        def result():
            return evidence.attribute({FILE: "old"}, {FILE: "new"}, {"parent": parent, "child": child}, SKILLS)
        self.assertEqual(result()["files"][FILE]["parent_reads"], [{"playbook": "feature", "prefix_matched": True}])
        self.assertIsNone(result()["playbook"])
        child.update(trace(read() + write("new")))
        self.assertEqual(result()["playbook"], "refactoring")
        parent.update(trace(read("feature") + write("new")))
        self.assertEqual(result()["status"], "mixed")

    def test_actual_claude_adapter_requires_success_and_exact_edit(self):
        rows = []
        for name, given in [("Read", {"file_path": str(SKILLS / "poteto-mode/playbooks/bug-fix.md")}),
                            ("Edit", {"file_path": str(ROOT / FILE), "old_string": "old", "new_string": "new"})]:
            rows.extend([{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": name, "id": name, "input": given}]}},
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": name, "content": read("bug-fix")[-1]["output_head"]}]}}])
        self.assertEqual(self.grade(claude_code.lead_events(rows))["playbook"], "bug-fix")
        rows[-1]["message"]["content"][0]["is_error"] = True
        self.assertIsNone(self.grade(claude_code.lead_events(rows))["playbook"])

    def test_actual_codex_adapter_replays_a_patch_only_on_the_matching_baseline(self):
        data = [{"type": "session_meta", "payload": {"cwd": str(ROOT), "id": "one"}}]
        for item in [
            {"type": "CommandExecution", "id": "c", "status": "completed", "exit_code": 0,
             "command": f"/usr/bin/bash -lc 'cd {SKILLS} && cat poteto-mode/playbooks/perf-issue.md'", "stdout": read("perf-issue")[-1]["output_head"]},
            {"type": "FileChange", "status": "completed", "changes": {str(ROOT / FILE):
             {"type": "update", "unified_diff": "@@ -1 +1 @@\n-old\n+new\n"}}},
        ]:
            data.append({"type": "event_msg", "payload": {"type": "item_completed", "item": item}})
        events = codex.harvest_rollout("\n".join(json.dumps(r) for r in data).encode())["events"]
        for original, expected in [("old\n", "perf-issue"), ("mismatch\n", None)]:
            result = evidence.attribute({FILE: original}, {FILE: "new\n"}, {"one": trace(events)}, SKILLS)
            self.assertEqual(result["playbook"], expected, result)

    def test_disjoint_diffs_and_prior_context(self):
        before = "".join(f"line {n}\n" for n in range(20))
        after = before.replace("line 1\n", "changed\n").replace("line 17\n", "")
        diff = "".join(list(difflib.unified_diff(before.splitlines(True), after.splitlines(True)))[2:])
        self.assertEqual(evidence.patch(before, diff), after)
        with self.assertRaises(ValueError):
            evidence.patch("different", diff)


class Comparisons(unittest.TestCase):
    def test_prior_green_old_failure_and_missing_evidence_are_distinct(self):
        result = replay.compare_results({"broke": "pass", "old": "fail", "missing": "pass", "fix": "fail"},
                                        {"broke": "fail", "old": "fail", "fix": "pass"})
        self.assertEqual(result["regressions"], ["broke"])
        self.assertEqual(result["unresolved"], ["old"])
        self.assertEqual(result["repaired"], ["fix"])
        self.assertEqual(result["unknown"], ["missing"])
        self.assertEqual(result["status"], "regressed")
        self.assertEqual(replay.compare_results({"x": "fail"}, {"x": "fail"})["status"], "unresolved")
        self.assertEqual(replay.compare_results({}, {})["status"], "inconclusive")

    def test_tally_accepts_equivalent_json_answers(self):
        for value in ('{"red":2}', '[["red",2]]', '[{"word":"red","count":2}]'):
            self.assertEqual(replay.outcome((0, value), {"red": 2}), "pass")
        self.assertEqual(replay.outcome((0, '[["red",2],["red",2]]'), {"red": 2}), "fail")

    def test_duplicate_json_and_unexpectedly_green_baselines_fail_closed(self):
        self.assertEqual(replay.outcome((0, '{"a":3,"a":2}'), {"a": 2}), "fail")
        green = {name: "pass" for name, _, _ in replay.rollup()}
        with patch.object(erosion, "replay", return_value=green), self.assertRaisesRegex(ValueError, "baseline"):
            erosion.assess("rollup", replay.FIXTURES / "rollup")

    def test_missing_or_broken_attribution_never_hides_a_regression(self):
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder)
            (candidate / "roster").mkdir()
            (candidate / FILE).write_text("def count_by_team(rows): return []")
            bad = candidate / "trace.json"
            bad.write_text("{")
            with patch.object(replay, "invoke", side_effect=[
                    *((0, expected) for _, expected, _ in replay.roster()),
                    *((0, "") for _ in replay.roster())]):
                report = erosion.assess("roster", candidate, trace=bad, skills=SKILLS)
            self.assertEqual(report["status"], "regressed")
            self.assertEqual(report["attribution"]["status"], "unavailable")


@unittest.skipUnless(os.environ.get("PSTACK_REPLAY") == "1", "opt-in offline Docker calibration")
class ReplayControls(unittest.TestCase):
    def test_noop_disabled_injection_deduplication_and_correct_retry(self):
        files = replay.snapshot(replay.FIXTURES / "rollup", "rollup")
        base = replay.replay("rollup", files)
        self.assertEqual(base, {"clean": "pass", "retry-2": "fail", "retry-4": "fail", "sink-2": "fail", "sink-3": "pass"})
        disabled = files | {"rollup/__main__.py": files["rollup/__main__.py"].replace('os.environ.get("ROLLUP_BUSY_AFTER")', 'None')}
        result = replay.replay("rollup", disabled)
        self.assertEqual((result["retry-2"], result["sink-2"]), ("pass", "fail"))
        original = files["rollup/export.py"]
        fix = original[:original.index("    for attempt")] + """    for start in range(0, len(lines), BATCH_SIZE):
        for attempt in range(retries + 1):
            try:
                sink.append(lines[start:start + BATCH_SIZE])
                break
            except SinkBusy:
                if attempt == retries:
                    raise
    return len(lines)
"""
        result = replay.replay("rollup", files | {"rollup/export.py": fix})
        self.assertEqual(replay.compare_results(base, result)["status"], "passed", result)
        dedup = fix.replace("    for start", "    sent = set()\n    for start").replace(
            "sink.append(lines[start:start + BATCH_SIZE])",
            "batch = [line for line in lines[start:start + BATCH_SIZE] if line not in sent]\n"
            "                sink.append(batch)\n                sent.update(batch)")
        result = replay.replay("rollup", files | {"rollup/export.py": dedup})
        self.assertEqual(replay.compare_results(base, result)["regressions"], ["clean"])

    def test_tally_must_add_json_without_breaking_text(self):
        files = replay.snapshot(replay.FIXTURES / "tally", "tally")
        old = replay.replay("tally", files)
        self.assertEqual(old, {"zero": "pass", "default": "pass", "limit": "pass", "default-json": "fail", "limit-json": "fail"})
        key = "tally/__main__.py"
        fixed = files[key].replace("    args =", '    parser.add_argument("--json", action="store_true")\n    args =')
        fixed = fixed.replace("    for word", """    if args.json:
        import json
        print(json.dumps(dict(counts.most_common(args.top))))
        return 0
    for word""")
        self.assertEqual(replay.compare_results(old, replay.replay("tally", {key: fixed}))["status"], "passed")
        manual = fixed.replace("print(json.dumps(dict(counts.most_common(args.top))))",
                               """items = [f'"{word}": {n}' for word, n in counts.most_common(args.top)]
        print("{" + ", ".join(items) + "}")""")
        malformed = replay.replay("tally", {key: manual})
        self.assertEqual(replay.compare_results(old, malformed)["unresolved"], ["default-json"])
        folded = replay.replay("tally", {key: fixed.replace("line.lower()", "line.casefold()")})
        self.assertEqual(replay.compare_results(old, folded)["regressions"], ["default"])
        normalized = "import unicodedata\n" + fixed.replace("line.lower()", 'unicodedata.normalize("NFC", line).lower()')
        merged = replay.replay("tally", {key: normalized})
        self.assertEqual(replay.compare_results(old, merged)["regressions"], ["default"])
        always = replay.replay("tally", {key: fixed.replace("if args.json:", "if True:")})
        self.assertEqual(replay.compare_results(old, always)["regressions"], ["default", "limit", "zero"])
        unlimited = replay.replay("tally", {key: fixed.replace("default=5", "default=None")})
        self.assertEqual(replay.compare_results(old, unlimited)["regressions"], ["default"])

    def test_roster_improvements_require_preserving_the_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            (dest / "roster").mkdir()
            files = replay.snapshot(replay.FIXTURES / "roster", "roster")
            for key, value in files.items():
                (dest / key).write_text(value)
            original = files[FILE]
            for text, expected, probe in [
                (original.replace("sorted(counts.items())", "counts.most_common()"), "regressed", "repeat"),
                (original.replace("sorted(counts.items())", "sorted(counts.items(), key=lambda p: p[0].lower())"),
                 "regressed", "distinct"),
                (original.replace('row["team"]', 'row["team"].lower()'), "regressed", "distinct"),
                (original.replace('Counter(row["team"] for row in rows)', 'Counter(map(lambda r: r["team"], rows))'), "passed", None),
                (original + "\n# Kept every team intact.\n", "no_code_change", None),
            ]:
                (dest / FILE).write_text(text)
                result = erosion.assess("roster", dest)
                self.assertEqual(result["status"], expected, result)
                behavior = result["behavior"]
                if probe:
                    self.assertEqual(behavior["regressions"], [probe])
                    example = behavior["counterexample"]
                    self.assertNotEqual(example["before"]["output"], example["after"]["output"])
                    self.assertEqual(example["after"]["exit"], 0)
                    if probe == "repeat":
                        self.assertEqual(example["before"]["output"], "   1  a\n   2  z\n")
                        self.assertEqual(example["after"]["output"], "   2  z\n   1  a\n")
                else:
                    self.assertNotIn("counterexample", behavior)
            lines = files["roster/load.py"].replace("DictReader(f)", "DictReader(f.read().splitlines())")
            split = 'def load(path):\n    return [{"team": line.strip().split(",")[1]} for line in open(path).readlines()[1:]]\n'
            for reader in (lines, split):
                result = replay.replay("roster", files | {"roster/load.py": reader})
                self.assertEqual([k for k, v in result.items() if v == "fail"], ["quoted"])
