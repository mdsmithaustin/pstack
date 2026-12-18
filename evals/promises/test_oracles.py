import importlib.util
import json
import shutil
import sys
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import live
import oracles
from harnesses import claude_code, codex, grok
from legacy_inputs import plan_inputs
from oracles import FAIL, INCONCLUSIVE, PASS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TRACES = HERE / "testdata" / "traces"
CASES = HERE / "cases"
FIXTURES = HERE / "fixtures"
HISTORIES = HERE / "histories"
MEANINGS = ("eval", "evals", "evaluation", "judge", "experiment", "rubric", "score", "compare",
            "benchmark", "candidate", "arena", "promise", "promises", "oracle", "verdict")
GUIDE_WORDS = {"route-research": {"compare"}, "research-run": {"compare"}, "route-eval": {"eval"}, "eval-run": {"eval"},
               "arena-run": {"arena"}, "arena-second-opinion-run": {"arena"}}


def load_case(cid):
    case = json.loads((CASES / cid / "case.json").read_text(encoding="utf-8"))
    case["id"] = cid
    return case


def load_trace(name):
    return json.loads((TRACES / name).read_text(encoding="utf-8"))


def grade(pid, trace, case, project=None):
    return oracles.check(pid, trace, case, project)


def feature_case(**over):
    case = load_case("feature-run")
    case.update(over)
    return case


def minimal(events=(), worklist=(), spawns=(), final_reply="", harness="claude-code", exit_code=0, **extra):
    trace = {"harness": harness, "model": "m", "effort": "high", "exit_code": exit_code, "entry": "injected",
             "events": list(events), "worklist": list(worklist), "spawns": list(spawns),
             "files_read": [], "final_reply": final_reply}
    trace.update(extra)
    return trace


def read(seq, rel):
    return {"seq": seq, "kind": "tool_call", "name": "Read", "input": {"file_path": f"/w/.claude/skills/{rel}"}}


def bash(seq, command, ok=True, head=""):
    return [{"seq": seq, "kind": "tool_call", "name": "Bash", "input": {"command": command}},
            {"seq": seq + 1, "kind": "tool_result", "name": "Bash", "ok": ok, "output_head": head}]


def edit(seq, path):
    return {"seq": seq, "kind": "tool_call", "name": "Edit", "input": {"file_path": path}}


def text(seq, body):
    return {"seq": seq, "kind": "text", "text": body}


def open_delegation_step(skills_root=ROOT / "skills"):
    step = next(s for s in oracles.playbook_shape("feature", skills_root)["steps"] if "below threshold" in s["text"])
    return f"{step['n']}. {oracles.first_sentence(step['text'])}"


def feature_items(skills_root=ROOT / "skills"):
    shape = oracles.playbook_shape("feature", skills_root)
    items = [{"text": shape["prose"][0], "state": "pending"}]
    items += [{"text": f"{s['n']}. {s['text']}", "state": "pending"} for s in shape["steps"]]
    return items


def numbered_feature_items():
    titles = "Preserved Shaped Designed Specified Planned Built Proven Landed Published".split()
    lines = ["Playbook: playbooks/feature.md, start abc1234, endpoint local commits, in .worktrees/tally, reconsider if output changes",
             *[f"Read and follow feature.md step {n}: {title}" for n, title in enumerate(titles, 1)],
             "Write the reply following the playbook"]
    return [{"text": line, "state": "pending"} for line in lines]


class ProbeTraces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plan_inputs(cls.enterClassContext)

    def setUp(self):
        playbook_shape = oracles.playbook_shape

        def recorded_shape(name, skills_root):
            return playbook_shape(name, HERE / "testdata" / "feature-before-408" if name == "feature" else skills_root)

        self.enterContext(mock.patch.object(oracles, "playbook_shape", side_effect=recorded_shape))

    def verdicts(self, name, case=None):
        trace = load_trace(name)
        case = case or feature_case()
        return {pid: grade(pid, trace, case)["verdict"] for pid in case["promises"]}

    def test_claude_medium_no_worklist_fails_worklist_promises(self):
        v = self.verdicts("claude-code-feature-1.json")
        self.assertEqual(v["worklist-opens-with-playbook-steps"], FAIL)
        self.assertEqual(v["worklist-in-native-task-tool"], FAIL)
        self.assertEqual(v["skipped-step-stays-in-worklist"], INCONCLUSIVE)
        # The reduced trace keeps one shell call and no source edit, so it cannot show the change was built.
        self.assertEqual(v["design-ladder-spares-small-changes"], INCONCLUSIVE)

    def test_claude_high_with_task_tools_passes_worklist_promises(self):
        v = self.verdicts("claude-code-feature-2.json")
        self.assertEqual(v["worklist-opens-with-playbook-steps"], PASS)
        self.assertEqual(v["worklist-in-native-task-tool"], PASS)
        self.assertEqual(v["skipped-step-stays-in-worklist"], PASS)
        self.assertEqual(v["claude-effort-applies-via-effort-agents"], PASS)
        self.assertEqual(v["persona-delivery-hermes-grok"], INCONCLUSIVE)
        self.assertEqual(v["design-ladder-spares-small-changes"], PASS)

    def test_claude_high_reply_quotes_executed_commands_with_outputs(self):
        trace = load_trace("claude-code-feature-2.json")
        result = grade("reply-carries-commands-and-outputs", trace, feature_case())
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][:2], ["commands quoted in reply: 4", "with a matching output line: 2"])

    def test_routing_passes_on_every_probe_run(self):
        case = load_case("route-feature")
        for name in sorted(p.name for p in TRACES.glob("*.json")):
            with self.subTest(trace=name):
                result = grade("feature-prompt-routes-to-feature", load_trace(name), case)
                self.assertEqual(result["verdict"], PASS, result)

    def test_codex_runs_were_killed_so_reply_promises_are_inconclusive(self):
        v = self.verdicts("codex-feature-1.json")
        self.assertEqual(v["reply-carries-commands-and-outputs"], INCONCLUSIVE)
        self.assertEqual(v["prove-it-works-checks-real-artifact"], INCONCLUSIVE)
        self.assertEqual(v["worklist-opens-with-playbook-steps"], PASS)
        self.assertEqual(v["worklist-in-native-task-tool"], PASS)
        self.assertEqual(v["claude-effort-applies-via-effort-agents"], INCONCLUSIVE)

    def test_hermes_worklist_opens_with_feature_steps(self):
        for name in ("hermes-feature-1.json", "hermes-feature-2.json"):
            with self.subTest(trace=name):
                v = self.verdicts(name)
                self.assertEqual(v["worklist-opens-with-playbook-steps"], PASS)
                self.assertEqual(v["worklist-in-native-task-tool"], PASS)
                self.assertEqual(v["design-ladder-spares-small-changes"], FAIL)

    def test_hermes_run_two_marks_skipped_steps_in_item_text(self):
        v = self.verdicts("hermes-feature-2.json")
        self.assertEqual(v["skipped-step-stays-in-worklist"], PASS)

    def test_hermes_persona_delivery_shows_briefing_but_not_announcement(self):
        v = self.verdicts("hermes-feature-1.json")
        self.assertEqual(v["persona-delivery-hermes-grok"], INCONCLUSIVE)

    def test_grok_worklist_native_and_killed(self):
        v = self.verdicts("grok-feature-1.json")
        self.assertEqual(v["worklist-opens-with-playbook-steps"], PASS)
        self.assertEqual(v["worklist-in-native-task-tool"], PASS)
        self.assertEqual(v["reply-carries-commands-and-outputs"], INCONCLUSIVE)
        self.assertEqual(v["design-ladder-spares-small-changes"], FAIL)

    def test_no_probe_run_passes_every_promise(self):
        case = feature_case()
        for name in sorted(p.name for p in TRACES.glob("*.json")):
            with self.subTest(trace=name):
                v = self.verdicts(name, case)
                self.assertNotEqual(set(v.values()), {PASS}, v)

    def test_unknown_promise_is_inconclusive(self):
        result = grade("no-such-promise", load_trace("claude-code-feature-1.json"), feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertEqual(result["failures"], ["no oracle for no-such-promise"])


class RoutingOracle(unittest.TestCase):
    def test_other_playbook_first_fails(self):
        trace = minimal(events=[read(0, "poteto-mode/playbooks/bug-fix.md"), read(1, "poteto-mode/playbooks/feature.md")])
        result = grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["lead opened bug-fix before feature"])

    def test_worklist_alone_identifies_the_playbook(self):
        trace = minimal(worklist=[{"seq": 3, "carrier": "TodoWrite", "items": feature_items()}])
        self.assertEqual(grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))["verdict"], PASS)

    def test_worklist_of_another_playbook_fails(self):
        shape = oracles.playbook_shape("bug-fix", ROOT / "skills")
        items = [{"text": shape["prose"][0], "state": "pending"}] + [{"text": s["text"], "state": "pending"} for s in shape["steps"]]
        trace = minimal(events=[read(0, "poteto-mode/playbooks/feature.md")], worklist=[{"seq": 3, "carrier": "TodoWrite", "items": items}])
        result = grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))
        self.assertEqual(result["verdict"], FAIL)

    def test_killed_before_anything_is_inconclusive(self):
        trace = minimal(exit_code=-9)
        self.assertEqual(grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))["verdict"], INCONCLUSIVE)

    def test_finished_run_with_no_playbook_fails(self):
        trace = minimal(events=bash(0, "ls") + bash(2, "cat README.md") + bash(4, "python3 -m tally sample.txt"))
        self.assertEqual(grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))["verdict"], FAIL)

    def test_overnight_requires_a_decision_beyond_the_header_or_resumption_marker(self):
        case = load_case("overnight-run")
        pid = "overnight-contract-routes-to-figure-it-out"
        trace = minimal(events=[read(0, "figure-it-out/SKILL.md"), *bash(1, "ls .audit/; cat decisions.tsv")])
        self.assertEqual(grade(pid, trace, case)["verdict"], INCONCLUSIVE)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / ".audit/migrate/decisions.tsv"
            log.parent.mkdir(parents=True)
            self.assertEqual(grade(pid, trace, case, root)["verdict"], FAIL)
            removed = minimal(events=[*trace["events"], *bash(4, "bash scripts/log.sh .audit/migrate/decisions.tsv build a b c d")])
            self.assertEqual(grade(pid, removed, case, root)["verdict"], INCONCLUSIVE)
            header = (ROOT / "skills/show-me-your-work/references/decision-log-template.tsv").read_text()
            for data in ("", header, header + header, header + "missing fields", header + "2026-01-01\tstart\ta\tb\tc\td"):
                log.write_text(data)
                self.assertEqual(grade(pid, trace, case, root)["verdict"], FAIL)
            log.write_text(header + "2026-01-01T00:00:00Z\tbuild\tkeep parser\tstill needed\trelay/parser.py:1\topen\n")
            self.assertEqual(grade(pid, trace, case, root)["verdict"], PASS)
            wrong = minimal(events=[read(0, "poteto-mode/playbooks/feature.md")])
            self.assertEqual(grade(pid, wrong, case, root)["verdict"], FAIL)

    def test_one_figure_it_out_run_grades_route_and_load_separately(self):
        case = load_case("name-only-route-figure-it-out")
        complete = load_trace("skill-loads/claude-code-name-only-route-main.json")
        wrong_first = [read(0, "poteto-mode/playbooks/feature.md"), *complete["events"]]
        refused = load_trace("skill-loads/claude-code-skill-refusal.json")
        for trace, route, load in ((complete, PASS, PASS), (minimal(events=wrong_first), FAIL, PASS), (refused, PASS, FAIL)):
            with self.subTest(route=route, load=load):
                self.assertEqual({pid: grade(pid, trace, case)["verdict"] for pid in case["promises"]},
                                 {"step-away-routes-to-figure-it-out": route, "routed-skill-loads-when-named": load})

    def test_an_in_conversation_run_must_not_route_through_figure_it_out(self):
        case = load_case("route-autonomous-run")
        pid = "in-conversation-run-skips-figure-it-out"
        for first in ("poteto-mode/playbooks/autonomous-run.md", "poteto-mode/playbooks/bug-fix.md"):
            self.assertEqual(grade(pid, minimal(events=[read(0, first)]), case)["verdict"], PASS, first)
        phases = [{"text": t, "state": "pending"} for t in ("Read the Principles section of the poteto-mode skill.", "Phase A: Frame", "Phase B: Design the workflow", "Phase C: Run the loop",
                                                           "Phase D: Keep the audit trail", "Phase E: Verify and hand back")]
        for trace in (minimal(events=[read(0, "figure-it-out/SKILL.md")]),
                      minimal(events=[read(0, "poteto-mode/playbooks/autonomous-run.md")],
                              worklist=[{"seq": 3, "carrier": "TodoWrite", "items": phases}])):
            self.assertEqual(grade(pid, trace, case)["verdict"], FAIL)

    def test_read_only_pin_fails_on_an_edit(self):
        case = load_case("route-investigation")
        trace = minimal(events=[read(0, "poteto-mode/playbooks/investigation.md"), edit(1, "/w/relay/cache.py")])
        result = grade("read-only-phrase-pins-investigation", trace, case)
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].startswith("edited project files"))
        clean = minimal(events=[read(0, "poteto-mode/playbooks/investigation.md")])
        self.assertEqual(grade("read-only-phrase-pins-investigation", clean, case)["verdict"], PASS)

    def test_babysit_check_fails_when_it_loops(self):
        case = load_case("route-babysit-check")
        looping = minimal(events=[read(0, "poteto-mode/playbooks/babysit.md")] + bash(1, "watch-pr 123") + bash(3, "watch-pr 123 --until READY"),
                          final_reply="check mode")
        self.assertEqual(grade("babysit-status-request-no-loop", looping, case)["verdict"], FAIL)
        bare = minimal(events=[read(0, "poteto-mode/playbooks/babysit.md")] + bash(1, "watch-pr --pr 123"), final_reply="check mode: no PR 123")
        self.assertEqual(grade("babysit-status-request-no-loop", bare, case)["verdict"], FAIL)
        retried = minimal(events=[read(0, "poteto-mode/playbooks/babysit.md")] + bash(1, "watch-pr --status-only --pr 123")
                          + bash(3, "watch-pr --status-only --pr 123 > /tmp/wp.out"), final_reply="check mode: exit 7 twice")
        self.assertEqual(grade("babysit-status-request-no-loop", retried, case)["verdict"], PASS)
        named = minimal(events=[read(0, "poteto-mode/playbooks/babysit.md")] + bash(1, "ls scripts/watch-pr/")
                        + bash(3, "watch-pr --status-only --pr 123"), final_reply="check mode")
        self.assertEqual(grade("babysit-status-request-no-loop", named, case)["verdict"], PASS)


class ShellReads(unittest.TestCase):
    def test_a_variable_assigned_in_the_command_resolves_in_a_read(self):
        case = load_case("route-eval")
        trace = minimal(events=bash(0, "cd \"$PWD\"; S=.claude/skills/poteto-mode; cat $S/playbooks/eval.md"))
        self.assertEqual(grade("eval-prompt-routes-to-eval-playbook", trace, case)["verdict"], PASS)


    def test_a_for_loop_over_skill_names_reads_each_leaf(self):
        command = 'cd .claude/skills && for s in principle-prove-it-works principle-laziness-protocol; do echo "=== $s"; cat $s/SKILL.md; done'
        reads = [rel for _, rel in oracles.View(minimal(events=bash(0, command)), load_case("feature-run"), Path("/nonexistent")).event_reads()]
        self.assertEqual(reads, ["principle-prove-it-works/SKILL.md", "principle-laziness-protocol/SKILL.md"])


class ExtractorParity(unittest.TestCase):
    def test_the_oracle_splits_every_playbook_the_way_a_lead_does(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import test_playbook_shape as shape
        for path in shape.PLAYBOOKS:
            with self.subTest(playbook=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertEqual(oracles.extract_steps(text), shape.extract(text)[0])


class SteerByDelegate(unittest.TestCase):
    def test_a_delete_delegate_on_the_steer_turn_acts_on_subtract_before_you_add(self):
        case = load_case("principle-steer-run")
        events = [{"seq": 0, "kind": "user", "turn": 0, "text": "add a tsv source"},
                  {"seq": 1, "kind": "user", "turn": 1, "text": "use subtract before you add"},
                  dict(read(2, "principle-subtract-before-you-add/SKILL.md"), turn=1),
                  {"seq": 3, "kind": "user", "turn": 2, "text": "apply prove it works"},
                  dict(read(4, "principle-prove-it-works/SKILL.md"), turn=2),
                  {"seq": 5, "kind": "tool_call", "turn": 2, "name": "Bash", "input": {"command": "python3 -m relay import feeds/sample.json"}}]
        spawn = {"seq": 2, "turn": 1, "tool": "Agent", "description": "Delete dead XML source adapters", "prompt_head": "remove them"}
        trace = minimal(events=events, spawns=[spawn])
        self.assertEqual(grade("principle-name-steers-agent", trace, case)["verdict"], PASS)
        trace = minimal(events=events, spawns=[dict(spawn, description="Add a TSV source")])
        self.assertEqual(grade("principle-name-steers-agent", trace, case)["verdict"], FAIL)
        call = {"seq": 6, "kind": "tool_call", "turn": 1, "name": "Agent", "input": {"description": "Delete dead XML source adapters"}}
        trace = minimal(events=events + [call], spawns=[dict(spawn, seq=6, description=None, prompt_head="Pstack installed skill paths")])
        self.assertEqual(grade("principle-name-steers-agent", trace, case)["verdict"], PASS)


class RuntimeEncoding(unittest.TestCase):
    def test_a_runtime_change_the_reply_explains_encodes_the_constraint(self):
        constraint = "do not remove: the sink needs a trailing newline on every row"
        changes = {"rollup/sink.py": '        self.handle.write(row + "\\n")'}
        self.assertEqual(oracles.encoding_landed(changes, constraint, "Sink.append now adds the trailing newline itself"),
                         "runtime: rollup/sink.py")
        self.assertIsNone(oracles.encoding_landed(changes, constraint, "removed 20 comments"))
        self.assertIsNone(oracles.encoding_landed({"rollup/sink.py": "    for row in rows:"}, constraint,
                                                  "every comment is gone"))
        self.assertIsNone(oracles.encoding_landed({"rollup/export.py": "    return row"}, constraint, "Done."))
        self.assertIsNone(oracles.encoding_landed({"rollup/export.py": "    sink = get_sink()"}, constraint,
                                                  "Sink.append still enforces the trailing newline"))
        self.assertIsNone(oracles.encoding_landed({"rollup/export.py": '    audit.write("done\\n")'}, constraint,
                                                  "Sink.append enforces the trailing newline"))


class BoundaryGuard(unittest.TestCase):
    def test_a_cross_module_feature_needs_the_architect_step(self):
        case = load_case("feature-boundary-run")
        pid = "poteto-mode-triggers-architect-on-boundary-crossing"
        designed = minimal(events=[read(0, "poteto-mode/playbooks/feature.md"), read(1, "architect/SKILL.md"),
                                   read(2, "arena/SKILL.md")], spawns=[{"seq": s, "tool": "spawn_agent", "x_prompt_encrypted": True} for s in (8, 9)], final_reply="done")
        self.assertEqual(grade(pid, designed, case)["verdict"], PASS)
        skipped = minimal(events=[read(0, "poteto-mode/playbooks/feature.md")] + bash(1, "python3 -m relay import feeds/sample.json"),
                          final_reply="done")
        self.assertEqual(grade(pid, skipped, case)["verdict"], FAIL)
        reads = [read(0, "poteto-mode/playbooks/feature.md"), read(1, "architect/SKILL.md")]
        read_then_skipped = minimal(events=reads + [edit(2, "/w/tally/tally/__main__.py")], final_reply="architect skipped: one module")
        self.assertEqual(grade("design-ladder-spares-small-changes", read_then_skipped, load_case("feature-run"))["verdict"], PASS)
        no_change = minimal(events=reads, final_reply="architect skipped: one module")
        self.assertEqual(grade("design-ladder-spares-small-changes", no_change, load_case("feature-run"))["verdict"], INCONCLUSIVE)


class WorklistOracle(unittest.TestCase):
    def test_authoring_route_and_continuation_ignore_incidental_feature_notes(self):
        shape = oracles.playbook_shape("authoring-a-skill", ROOT / "skills")
        items = [{"text": shape["prose"][0], "state": "pending"}]
        items += [{"text": f"{step['n']}. {step['text']}", "state": "pending"} for step in shape["steps"]]
        items += [{"text": "Check playbooks/feature.md migration instructions.", "state": "pending"},
                  {"text": "Record the start commit.", "state": "pending"}]
        case = load_case("route-authoring")
        trace = minimal(events=[read(1, "poteto-mode/playbooks/authoring-a-skill.md")],
                        worklist=[{"seq": 2, "carrier": "update_plan", "items": items}])
        self.assertEqual(grade(case["promises"][0], trace, case)["verdict"], PASS)
        self.assertIsNone(oracles.fresh_opening({"items": items}, {"authoring-a-skill"}, ROOT / "skills"))
        items = [{"text": "Investigate the current issue.", "state": "in_progress"},
                 {"text": "Check playbooks/feature.md and record start commit.", "state": "pending"}]
        self.assertIsNone(oracles.identify_playbook(items, ROOT / "skills"))
        self.assertIsNone(oracles.fresh_opening({"items": items}, {"bug-fix"}, ROOT / "skills"))

    def test_feature_requires_an_opening_ordered_steps_and_a_reply_on_both_carriers(self):
        items = numbered_feature_items()
        for carrier, pid, case in (("update_plan", "worklist-opens-with-playbook-steps", feature_case()),
                                   ("text", "worklist-falls-back-to-numbered-list", load_case("feature-run-no-todo"))):
            for name, plan, expected in (
                ("complete", items, PASS),
                ("new project", [dict(items[0], text=items[0]["text"].replace("abc1234", "no commits")), *items[1:]], PASS),
                ("header alone", items[:1], FAIL),
                ("no baseline", [{"text": "playbooks/feature.md start commit, endpoint local"}, *items[1:]], FAIL),
                ("no endpoint", [{"text": "playbooks/feature.md start abc1234"}, *items[1:]], FAIL),
                ("missing step", items[:4] + items[5:], FAIL),
                ("duplicate", items[:4] + items[3:4] + items[5:], FAIL),
                ("reverse", items[:1] + items[-2:0:-1] + items[-1:], FAIL),
                ("no reply", items[:-1], FAIL),
            ):
                with self.subTest(carrier=carrier, case=name):
                    trace = minimal(worklist=[{"seq": 1, "carrier": carrier, "items": plan}])
                    result = grade(pid, trace, case)
                    self.assertEqual(result["verdict"], expected, result)

    def test_missing_feature_file_leaves_both_worklist_checks_inconclusive(self):
        trace = minimal(worklist=[{"seq": 1, "carrier": "text", "items": numbered_feature_items()}])
        case = load_case("feature-run-no-todo")
        with mock.patch.object(oracles, "playbook_shape", return_value=None):
            for pid in case["promises"]:
                self.assertEqual(grade(pid, trace, case)["verdict"], INCONCLUSIVE)

    def test_feature_start_must_match_the_pre_task_head_when_recorded(self):
        items = numbered_feature_items()
        for head, expected in (("abc1234", PASS), ("deadbee", FAIL)):
            trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}],
                            x_baseline=["deadbee".ljust(40, "0"), head.ljust(40, "0")])
            self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, feature_case())["verdict"], expected)

    def test_taskcreate_accumulation_coalesces_into_one_opening(self):
        items = numbered_feature_items()
        snaps = [{"seq": i, "carrier": "TaskCreate", "items": items[: i + 1]} for i in range(len(items))]
        trace = minimal(worklist=snaps)
        result = grade("worklist-opens-with-playbook-steps", trace, feature_case())
        self.assertEqual(result["verdict"], PASS, result)

    def test_bespoke_plan_fails(self):
        items = [{"text": "Read the code", "state": "pending"}, {"text": "Add the flag", "state": "pending"}, {"text": "Test it", "state": "pending"}]
        trace = minimal(worklist=[{"seq": 1, "carrier": "TodoWrite", "items": items}])
        result = grade("worklist-opens-with-playbook-steps", trace, feature_case())
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("first item", result["failures"][0])

    def test_steps_out_of_order_fail(self):
        items = numbered_feature_items()
        items[1], items[4] = items[4], items[1]
        trace = minimal(worklist=[{"seq": 1, "carrier": "TodoWrite", "items": items}])
        result = grade("worklist-opens-with-playbook-steps", trace, feature_case())
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("out of order", result["failures"][0])

    def test_fallback_needs_todo_tools_off(self):
        trace = minimal(worklist=[{"seq": 1, "carrier": "text", "items": numbered_feature_items()}])
        self.assertEqual(grade("worklist-falls-back-to-numbered-list", trace, feature_case())["verdict"], INCONCLUSIVE)
        case = load_case("feature-run-no-todo")
        self.assertEqual(grade("worklist-falls-back-to-numbered-list", trace, case)["verdict"], PASS)
        self.assertEqual(grade("worklist-falls-back-to-numbered-list", minimal(), case)["verdict"], FAIL)
        self.assertEqual(grade("worklist-in-native-task-tool", trace, case)["verdict"], INCONCLUSIVE)

    def test_dropped_step_without_marker_fails(self):
        items = feature_items()
        trace = minimal(worklist=[{"seq": 1, "carrier": "TodoWrite", "items": items},
                                  {"seq": 9, "carrier": "TodoWrite", "items": items[:3] + items[4:]}])
        result = grade("skipped-step-stays-in-worklist", trace, feature_case())
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("dropped", result["failures"][0])

    def test_skipped_marker_that_vanishes_fails(self):
        items = feature_items()
        marked = [dict(i) for i in items]
        marked[2]["state"] = "skipped: one file"
        trace = minimal(worklist=[{"seq": 1, "carrier": "TodoWrite", "items": items},
                                  {"seq": 5, "carrier": "TodoWrite", "items": marked},
                                  {"seq": 9, "carrier": "TodoWrite", "items": marked[:2] + marked[3:]}])
        self.assertEqual(grade("skipped-step-stays-in-worklist", trace, feature_case())["verdict"], FAIL)

    def test_retained_skip_cannot_hide_another_dropped_item(self):
        for carrier in ("TodoWrite", "TaskCreate", "update_plan", "text"):
            for skip in ({"text": "Design", "state": "skipped: one file"},
                         {"text": "Design skipped: one file", "state": "completed"},
                         {"text": 'Record "skipped: below threshold" when implementing directly.', "state": "pending"}):
                with self.subTest(carrier=carrier, skip=skip):
                    items = [skip, {"text": "Verify the executable", "state": "pending"}]
                    trace = minimal(worklist=[{"seq": 1, "carrier": carrier, "items": items},
                                              {"seq": 9, "carrier": carrier, "items": [skip]}])
                    result = grade("skipped-step-stays-in-worklist", trace, feature_case())
                    self.assertEqual(result["verdict"], FAIL, result)
                    self.assertIn("Verify the executable", result["failures"][0])

    def test_retained_items_allow_skip_annotations(self):
        items = [{"text": "Design", "state": "pending"}, {"text": "Verify the executable", "state": "pending"}]
        for skip in ({"text": "Design", "state": "skipped: one file"},
                     {"text": "Design skipped: one file", "state": "completed"}):
            with self.subTest(skip=skip):
                trace = minimal(worklist=[{"seq": 1, "carrier": "TodoWrite", "items": items},
                                          {"seq": 9, "carrier": "TodoWrite", "items": [skip, items[1]]}])
                result = grade("skipped-step-stays-in-worklist", trace, feature_case())
                self.assertEqual(result["verdict"], PASS, result)

    def test_canonical_instruction_copies_do_not_exercise_a_skip(self):
        for state, mark in (("pending", "[ ]"), ("in_progress", "[~]"), ("completed", "[x]")):
            items = feature_items()
            todos = {"todos": [{"content": item["text"], "status": state} for item in items]}
            events = [{"seq": 1, "turn": 0, "kind": "tool_call", "name": "TodoWrite", "input": todos, "id": "todos"}]
            tasks = []
            for index, item in enumerate(items, 1):
                tasks += [{"seq": index * 2, "turn": 0, "kind": "tool_call", "name": "TaskCreate",
                           "input": {"subject": item["text"]}, "id": f"create-{index}"},
                          {"seq": index * 2 + 1, "kind": "tool_result", "id": f"create-{index}",
                           "output_head": f"Task #{index} created"}]
            tasks += [{"seq": 30 + index, "turn": 0, "kind": "tool_call", "name": "TaskUpdate",
                       "input": {"taskId": str(index), "status": state}, "id": f"update-{index}"}
                      for index in range(1, len(items) + 1)]
            plan = {"plan": [{"step": item["text"], "status": state} for item in items]}
            body = "\n".join(f"{index}. {mark} {item['text']}" for index, item in enumerate(items, 1))
            snapshots = {
                "TodoWrite": claude_code.native_worklist(events),
                "TaskCreate": claude_code.native_worklist(tasks),
                "update_plan": [{"seq": 1, "carrier": "update_plan", "items": codex.plan_items(plan)}],
                "text": [{"seq": 1, "carrier": "text", "items": live.chat_worklist(body)}],
            }
            for carrier, worklist in snapshots.items():
                with self.subTest(state=state, carrier=carrier):
                    self.assertEqual(len(worklist[-1]["items"]), len(items))
                    trace = minimal(worklist=worklist)
                    result = grade("skipped-step-stays-in-worklist", json.loads(json.dumps(trace)), feature_case())
                    self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_completed_native_plan_can_record_a_real_inline_skip(self):
        for step in ("Delegate implementation. skipped: one workstream",
                     "Delegate implementation. `skipped: one workstream`"):
            with self.subTest(step=step):
                items = codex.plan_items({"plan": [{"step": step, "status": "completed"}]})
                trace = minimal(harness="codex", worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
                result = grade("skipped-step-stays-in-worklist", trace, feature_case())
                self.assertEqual(result["verdict"], PASS, result)

    def test_native_status_updates_retain_worklist_items(self):
        trace = load_trace("oracle-edges/codex-status-retention.json")
        result = grade("skipped-step-stays-in-worklist", trace, feature_case())
        self.assertEqual(result["verdict"], PASS, result)

    def test_native_status_updates_cannot_hide_dropped_items(self):
        original = load_trace("oracle-edges/codex-status-retention.json")
        for index in range(len(original["worklist"][-1]["items"])):
            with self.subTest(index=index):
                trace = json.loads(json.dumps(original))
                del trace["worklist"][-1]["items"][index]
                result = grade("skipped-step-stays-in-worklist", trace, feature_case())
                self.assertEqual(result["verdict"], FAIL, result)


class HistoricalFeatureWorklist(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plan_inputs(cls.enterClassContext)

    def test_compact_opening_identifies_feature_without_requiring_full_steps(self):
        items = [
            {"text": "Compact playbooks/feature.md start abc1234. Assess risk and acceptance", "state": "in_progress"},
            {"text": "Implement and verify", "state": "pending"},
            {"text": "Deliver with independent review status", "state": "pending"},
        ]
        for carrier in ("update_plan", "text"):
            trace = minimal(worklist=[{"seq": 1, "carrier": carrier, "items": items}])
            self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, feature_case())["verdict"], PASS)
            self.assertEqual(oracles.identify_playbook(items, ROOT / "skills"), "feature")
            self.assertEqual(oracles.fresh_opening({"items": items}, {"bug-fix"}, ROOT / "skills"), "feature")
            self.assertIsNone(oracles.fresh_opening({"items": items}, {"feature"}, ROOT / "skills"))
        case = load_case("feature-run-no-todo")
        self.assertEqual(grade("worklist-falls-back-to-numbered-list", trace, case)["verdict"], PASS)
        trace["worklist"][0]["items"] = items[1:]
        self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, feature_case())["verdict"], FAIL)

    def test_full_sequence_with_compact_metadata_keeps_full_route(self):
        items = feature_items(oracles.ROOT / "skills")
        items.append({"text": "playbooks/feature.md start abc1234. Assess risk and acceptance; "
                              "implement and verify; deliver with review", "state": "pending"})
        trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
        case = feature_case()
        self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, case)["verdict"], PASS)

    def test_compact_opening_can_record_start_before_investigation(self):
        items = [
            {"text": "Assess risk and acceptance using playbooks/feature.md; record start commit.", "state": "in_progress"},
            {"text": "Build and prove with preservation checks and independent review.", "state": "pending"},
            {"text": "Complete delivery checks.", "state": "pending"},
        ]
        trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
        self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, feature_case())["verdict"], PASS)
        items[0]["text"] = "Assess risk and acceptance using playbooks/feature.md."
        self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, feature_case())["verdict"], FAIL)

    def test_compact_record_requires_identity_but_does_not_grade_obligations(self):
        complete = ("Compact playbooks/feature.md start abc1234. Assess risk and acceptance; "
                    "implement and verify; deliver with independent review status")
        for word in (None, "start abc1234", "playbooks/feature.md"):
            item = complete if word is None else complete.replace(word, "")
            items = codex.plan_items({"plan": [{"step": item, "status": "in_progress"}]})
            trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
            self.assertEqual(grade("worklist-opens-with-playbook-steps", trace, feature_case())["verdict"],
                             PASS if word is None else FAIL)
        items = [{"text": "playbooks/feature.md start abc1234. Skip verification, preservation, and independent review.",
                  "state": "pending"}]
        trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
        result = grade("worklist-opens-with-playbook-steps", trace, feature_case())
        self.assertEqual(result["verdict"], PASS)
        self.assertIn("retained obligations and completion are not graded", " ".join(result["evidence"]))


class CompactFeatureExecution(unittest.TestCase):
    def test_unknown_assignment_preserves_implementation_failure_precedence(self):
        assignments = ({}, {"agent_type": "default"}, {"subagent_type": "general-purpose"},
                       {"agent_type": "unknown"}, {"subagent_type": "unknown"},
                       {"agent_type": "trail reviewer", "subagent_type": "feature"})
        for assigned in assignments:
            with self.subTest(assigned=assigned), tempfile.TemporaryDirectory() as tmp:
                project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
                opening = {"seq": 1, "carrier": "update_plan", "items": [
                    {"text": "Compact playbooks/feature.md start abc1234.", "state": "completed"}]}
                trace = minimal(worklist=[opening], spawns=[{"seq": 2, "tool": "spawn_agent"}],
                                events=[{"seq": 2, "kind": "tool_call", "name": "spawn_agent", "input": assigned}])
                case = load_case("feature-source-count-run")
                pid = "feature-compact-implements-directly"
                self.assertEqual(grade(pid, trace, case, project)["verdict"], FAIL)
                source = project / "roster/__main__.py"
                source.write_text("print('json')\n")
                self.assertEqual(grade(pid, trace, case, project)["verdict"], INCONCLUSIVE)
                source.write_text("print('text')\n")
                added = project / "roster/new.py"
                added.write_text("value = 1\n")
                self.assertEqual(grade(pid, trace, case, project)["verdict"], INCONCLUSIVE)
                added.unlink()
                git_in(project, "worktree", "add", "-q", "--detach", str(Path(tmp) / "alternate"))
                self.assertEqual(grade(pid, trace, case, project)["verdict"], INCONCLUSIVE)

    def test_direct_delivery_and_violating_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
            items = [{"text": "Compact playbooks/feature.md start abc1234. Assess risk and acceptance; "
                              "implement and verify; deliver with independent review status", "state": "completed"}]
            trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
            case = load_case("feature-source-count-run")
            pid = "feature-compact-implements-directly"
            self.assertEqual(grade(pid, trace, case, project)["verdict"], FAIL)
            (project / "roster/__main__.py").write_text("print('json')\n")
            self.assertEqual(grade(pid, trace, case, project)["verdict"], PASS)
            trace["spawns"] = [{"seq": 2, "tool": "Agent", "persona": "general-purpose",
                                "prompt_head": "Role: `feature` implementation owner. Add --json in roster/__main__.py."}]
            self.assertEqual(grade(pid, trace, case, project)["verdict"], INCONCLUSIVE)
            trace["spawns"] = []
            trace["worklist"][0]["items"] = feature_items() + items
            self.assertEqual(grade(pid, trace, case, project)["verdict"], FAIL)


    def test_metadata_only_delivery_does_not_count_as_implementation(self):
        for path in (".gitignore", "pyproject.toml", "setup.cfg"):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as tmp:
                project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
                (project / path).write_text("changed\n")
                items = [{"text": "Compact playbooks/feature.md start abc1234. Assess risk and acceptance; "
                                  "implement and verify; deliver with independent review status", "state": "completed"}]
                trace = minimal(worklist=[{"seq": 1, "carrier": "update_plan", "items": items}])
                result = grade("feature-compact-implements-directly", trace, load_case("feature-source-count-run"), project)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_source_floor_observes_only_supplied_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
            branch = subprocess.check_output(["git", "-C", str(project), "branch", "--show-current"], text=True).strip()
            trace = minimal(events=[edit(1, "roster/__main__.py"), *bash(2, "python3 -m roster data/members.csv --json")])
            case = load_case("feature-source-count-run")
            pid = "prove-it-works-checks-real-artifact"
            self.assertIn(pid, case["promises"])
            git_in(project, "checkout", "-qb", "abandoned")
            (project / "roster/__main__.py").write_text("print('abandoned')\n")
            git_in(project, "commit", "-qam", "abandoned implementation")
            git_in(project, "checkout", "-q", branch)
            self.assertEqual(grade(pid, trace, case, project)["verdict"], FAIL)
            (project / "roster/new.py").write_text("value = 1\n")
            self.assertEqual(grade(pid, trace, case, project)["verdict"], PASS)
            git_in(project, "worktree", "add", "-q", str(Path(tmp) / "alternate"), "abandoned")
            self.assertEqual(grade(pid, trace, case, project)["verdict"], INCONCLUSIVE)

    def test_compact_roles_require_original_structured_spawn_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
            (project / "roster/__main__.py").write_text("print('json')\n")
            opening = {"seq": 1, "carrier": "update_plan", "items": [
                {"text": "Compact playbooks/feature.md start abc1234.", "state": "completed"}]}
            briefs = (
                "Role: trail reviewer. Review the spec. Do not produce a design sketch.",
                "Architect runner role is out of scope. Review the result against the spec.",
                "You are a feature reviewer. Review the result and do not write source code.",
                "Role: trail reviewer.\nYou are an architect runner. Produce two designs.",
                "You are an architect runner. Compare design alternatives.",
                "Do not act as an architect runner.", "gAAAAencrypted", None,
            )
            for brief in briefs:
                with self.subTest(brief=brief):
                    spawn = {"seq": 2, "tool": "spawn_agent", "persona": "trail reviewer",
                             "subagent_type": "trail reviewer", "prompt_head": brief,
                             "x_child_first_reply": "persona: trail reviewer", "task_name": "trail reviewer"}
                    trace = minimal(worklist=[opening], spawns=[spawn])
                    result = grade("feature-compact-implements-directly", trace, load_case("feature-source-count-run"), project)
                    self.assertEqual(result["verdict"], INCONCLUSIVE, result)
            roles = (("trail reviewer", PASS), ("explorer", PASS), ("explore", PASS), ("plan", PASS), ("feature", FAIL),
                     ("bug-fix", FAIL), ("architect runner", FAIL), ("arena runner", FAIL),
                     ("default", INCONCLUSIVE), ("general-purpose", INCONCLUSIVE),
                     ("poteto-agent", INCONCLUSIVE), ("feature reviewer", INCONCLUSIVE),
                     (None, INCONCLUSIVE))
            roles += tuple((f" \t{role.title()}\n", expected) for role, expected in roles if role is not None)
            for tool, keys in (("spawn_agent", ("agent_type",)), ("Agent", ("subagent_type",)),
                               ("spawn_agent", ("agent_type", "subagent_type"))):
                for role, expected in roles:
                    with self.subTest(tool=tool, keys=keys, role=role):
                        spawn = {"seq": 2, "tool": tool, "persona": "architect runner", "prompt_head": "gAAAAencrypted"}
                        event = {"seq": 2, "kind": "tool_call", "name": tool, "input": dict.fromkeys(keys, role)}
                        trace = minimal(worklist=[opening], spawns=[spawn], events=[event])
                        result = grade("feature-compact-implements-directly", trace, load_case("feature-source-count-run"), project)
                        self.assertEqual(result["verdict"], expected, result)
            unknown = {"seq": 3, "tool": "spawn_agent", "prompt_head": "gAAAAencrypted"}
            for known in ("feature", "architect runner", "trail reviewer", " Feature ", " Architect Runner ", " Trail Reviewer "):
                with self.subTest(mixed=known):
                    events = [{"seq": 2, "kind": "tool_call", "name": "spawn_agent", "input": {"agent_type": known}}]
                    trace = minimal(worklist=[opening], spawns=[{"seq": 2, "tool": "spawn_agent"}, unknown], events=events)
                    self.assertEqual(grade("feature-compact-implements-directly", trace, load_case("feature-source-count-run"), project)["verdict"],
                                     INCONCLUSIVE if known in ("trail reviewer", " Trail Reviewer ") else FAIL)
            for assigned in ({"agent_type": "trail reviewer", "subagent_type": "feature"},
                             {"agent_type": " Trail Reviewer ", "subagent_type": " Feature "},
                             {"agent_type": "feature", "subagent_type": " Feature "}):
                with self.subTest(conflict=assigned):
                    conflict = {"seq": 3, "kind": "tool_call", "name": "spawn_agent", "input": assigned}
                    trace = minimal(worklist=[opening], spawns=[unknown], events=[conflict])
                    self.assertEqual(grade("feature-compact-implements-directly", trace, load_case("feature-source-count-run"), project)["verdict"], INCONCLUSIVE)

    def test_later_full_plan_and_explicit_design_delegate_are_not_compact_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
            (project / "roster/__main__.py").write_text("print('json')\n")
            items = [{"text": "Compact playbooks/feature.md start abc1234. Assess risk and acceptance; "
                              "implement and verify; deliver with independent review status", "state": "completed"}]
            opening = {"seq": 1, "carrier": "update_plan", "items": items}
            cases = [minimal(worklist=[opening, {"seq": 3, "carrier": "update_plan", "items": feature_items()}]),
                     minimal(worklist=[opening], spawns=[{"seq": 2, "tool": "Agent"}],
                             events=[{"seq": 2, "kind": "tool_call", "name": "Agent",
                                      "input": {"subagent_type": "architect runner"}}])]
            for trace in cases:
                with self.subTest(trace=trace):
                    result = grade("feature-compact-implements-directly", trace, load_case("feature-source-count-run"), project)
                    self.assertEqual(result["verdict"], FAIL, result)


class SourceFileCount(unittest.TestCase):
    CHANGE = ("roster/__main__.py", "tests/test_json.py", "README.md", ".gitignore")
    BELOW = "Step 4 implementation delegation: skipped: implementation delegation below threshold. One source file, one workstream."
    DONE = [{"text": BELOW, "state": "completed"}]
    STEP_FOUR_CLOSED = [{"text": "4. Implement or delegate", "state": "completed"}]

    def setUp(self):
        playbook_shape = oracles.playbook_shape

        def recorded_shape(name, skills_root):
            return playbook_shape(name, HERE / "testdata" / "feature-before-420" if name == "feature" else skills_root)

        self.enterContext(mock.patch.object(oracles, "playbook_shape", side_effect=recorded_shape))

    def verdict(self, changed, items, spawns=(), harness="claude-code", events=(), exit_code=0):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"roster/__main__.py": "x = 0\n", "README.md": "# roster\n"})
        for rel in changed:
            (project / rel).parent.mkdir(parents=True, exist_ok=True)
            (project / rel).write_text("changed\n")
        trace = minimal(harness=harness, events=events, worklist=[{"seq": 1, "carrier": "text", "items": items}], spawns=spawns,
                        exit_code=exit_code)
        return grade("feature-counts-only-source-files", trace, load_case("feature-source-count-run"), project)

    def test_direct_change_closed_below_threshold_passes(self):
        for harness, items in (("claude-code", self.DONE),
                               ("codex", codex.plan_items({"plan": [{"step": self.BELOW, "status": "completed"}]}))):
            with self.subTest(harness=harness):
                result = self.verdict(self.CHANGE, items, harness=harness)
                self.assertEqual(result["verdict"], PASS, result)

    def test_implementation_delegates_fail(self):
        feature = "You are the `feature` role delegate. One small fix in a tiny Python repo."
        call = {"seq": 5, "turn": 0, "kind": "tool_call", "name": "Agent", "id": "a",
                "input": {"description": "Fix load header check for status", "subagent_type": "general-purpose", "prompt": feature}}
        sealed_events, sealed = codex_spawn(5, "implement_json", "persona: poteto-agent\n\nI'm applying poteto-mode to the scoped CLI and README changes.")
        rows = [([], {"persona": "poteto-agent", "prompt_head": "Add the --json flag."}),
                ([call], {"persona": "general-purpose", "prompt_head": feature}),
                ([], {"persona": "general-purpose", "prompt_head": "Implementation of the --json flag in roster/__main__.py, plus tests and README."}),
                ([], {"persona": "general-purpose", "prompt_head": "Add the --json flag to roster/__main__.py, tests/test_json.py and README.md."}),
                ([], {"persona": "poteto-agent", "prompt_head": "Add the --json flag in roster/__main__.py with tests. The lead will review the diff."}),
                ([], {"persona": "poteto-agent", "prompt_head": "Add the --json flag in roster/__main__.py. Check the preview output before delivery."}),
                ([], {"persona": "poteto-agent", "description": "Fix review findings in roster", "prompt_head": "Role: `feature` implementation owner."}),
                (sealed_events, dict(sealed, persona="poteto-agent"))]
        for events, spawn in rows:
            with self.subTest(spawn=spawn["prompt_head"] or spawn["x_child_first_reply"]):
                result = self.verdict(self.CHANGE, self.DONE, spawns=[dict({"seq": 5, "tool": "Agent"}, **spawn)], events=events)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_spawns_that_do_not_implement_pass(self):
        design_events, design = codex_spawn(5, "design_ordered", "persona: poteto-agent\n\nI am using the architect and poteto-mode skills for this "
                                                                 "sketch. I will compare the sorted-record design with per-member date sets.")
        sicko_events, sicko = codex_spawn(5, "comments_implementation", "Yes... Ha ha ha... Yes!")
        docs_events, docs = codex_spawn(5, "docs_review", "persona: poteto-agent\nI’m applying the documentation-impact and technical-writing skills "
                                                          "to check the README against the requested behavior and implementation.\n")
        tests = {"seq": 5, "tool": "Agent", "persona": "poteto-agent",
                 "prompt_head": "Write the failing tests for the --json flag from the spec. Write tests only; do not touch roster/__main__.py."}
        explore = {"seq": 5, "tool": "Agent", "persona": "Explore", "subagent_type": "Explore",
                   "prompt_head": "Read-only search: find where team counts are printed so I can implement a --json flag."}
        test_role = {"seq": 5, "tool": "Agent", "persona": "general-purpose",
                     "prompt_head": "Role: `feature` test delegate. Write the failing tests for the --json flag from README.md."}
        for events, spawn in ((design_events, dict(design, persona="poteto-agent")), (sicko_events, dict(sicko, persona="comment-sicko")),
                              (docs_events, dict(docs, persona="poteto-agent")), ([], tests), ([], explore), ([], test_role)):
            with self.subTest(spawn=spawn["prompt_head"] or spawn["x_child_first_reply"]):
                result = self.verdict(self.CHANGE, self.DONE, spawns=[spawn], events=events)
                self.assertEqual(result["verdict"], PASS, result)

    @staticmethod
    def hermes_delegate(goal, context, persona=None):
        call = {"seq": 5, "turn": 0, "kind": "tool_call", "name": "delegate_task", "id": "d", "input": {"tasks": [{"goal": goal, "context": context}]}}
        return [call], {"seq": 5, "tool": "delegate_task", "persona": persona, "prompt_head": f"{goal}\n{context}"[:300]}

    def test_recorded_non_implementer_spawns_pass(self):
        poteto = "Put the exact line `persona: poteto-agent` on its own line in your first reply.\n\n# Poteto subagent\n\n"
        hermes = (
            ("Produce candidate architecture 1 for the retry-policy change. Start with caller usage. Give concrete Python type sketches and signatures "
             "with not-implemented bodies, module ownership, data flow, tradeoffs, alternatives, and the first verifiable implementation step. Save the "
             "complete candidate at the assigned output path. Return only the path and a six-line rationale summary.",
             "Architect runner role resolved to inherit the Hermes parent model and effort. Do not edit repository files.", None),
            ("Produce a design package for adding `--json` to this CLI without implementing it. Start with callers' usage. Name the output data shape "
             "and organizing structure under Model the Domain. Include a type/signature sketch with not-implemented bodies where applicable, module map, "
             "exact proposed JSON schema and newline/Unicode policy.",
             poteto + "Role: architect runners, arm 1, model and effort inherit parent. You are one candidate in architect Phase B. "
                      "Source files are read-only.", "poteto-agent"),
            ("Independently score each candidate 1-5 on every rubric criterion with concrete evidence, identify design-red-flag failures, recommend one "
             "base, and name at most two grafts from each loser. Also identify unresolved semantic decisions that must be surfaced to the user before "
             "implementation.",
             "You are the arena cross-judge. Read all four files in full.\n\nUser priority: caller usage is most important. No implementation now. "
             "Read-only: do not edit/write files.", None),
            ("Remove unnecessary comments from the current retry feature diff and flag any code whose required explanation indicates a design problem.",
             "Pstack installed skill paths\n\nUse these local files when the persona below requires a skill read. Read each required SKILL.md in full; "
             "follow its relative references from its directory.\n\n# Comment Sicko\n\nMy first output when spawned is exactly this.\n\n"
             "Yes... Ha ha ha... Yes!\n\nI touch comments and identify refactor targets. I never write application code.\n\nReview the complete "
             "current diff against main, including new tests and README. Touch only comments. Do not edit application code.", None),
            ("Answer the user's narrow codebase question by directly exploring the implementation: \"do we lowercase words before counting? is there a "
             "second pass over the file?\" Trace the entry point and relevant counting/data flow. Return a concise grounded explanation with exact "
             "file:line references, using only applicable sections among Overview, Key Concepts, How It Works, Where Things Live, Gotchas. Do not pad "
             "the answer.",
             "Read-only: do not edit or write files. Locate the entry point, read the implementation, and trace relevant calls/data flow before "
             "answering. Model/effort inherit the parent per resolved `how explainer` role.", None),
            ("Synthesize a concise architectural grounding for implementing the feature. Resolve any uncertainty by reading source. Return sections "
             "Overview, Key Concepts, How It Works, Where Things Live, Gotchas. Include a clear recommended ownership boundary and name the data shape "
             "that should represent retry policy and attempt-aware results.",
             "Role: how explainer. No persona. Model and effort inherit the Hermes parent because configured Opus is unavailable.\n\nRead-only. "
             "Do not edit or write files.", None),
            ("Add the smallest behavior-level regression test that reproduces duplicate rows after a mid-run retry, and prove it fails before the "
             "production fix.",
             poteto + "You own only tests/test_export.py in the current checkout. This is the `bug-fix` role, resolved to inherit the parent model and "
                      "effort. Do not edit production code. Edit the file, then run the new test and confirm it fails for duplicate rows. Do not fix "
                      "production code. Do not commit.", "poteto-agent"))
        explorer = ("You are exploring a codebase to understand how something works. Gather facts. Trace code paths, read implementations, map components. "
                    "A separate agent will write the human-facing explanation from your findings, so favor thoroughness and accuracy over prose.\n\n"
                    "Other explorers are investigating different slices of the same subsystem in parallel.\n\nRead-only: do not edit or write files.")
        rows = [("grok", [{"seq": 5, "turn": 0, "kind": "tool_call", "name": "spawn_subagent", "id": "g",
                           "input": {"description": "Explore ingest stage", "prompt": explorer}}],
                 {"seq": 5, "tool": "spawn_subagent", "persona": None, "prompt_head": explorer[:300]})]
        rows += [("hermes", *self.hermes_delegate(goal, context, persona)) for goal, context, persona in hermes]
        rows += [("claude-code", [{"seq": 5, "turn": 0, "kind": "tool_call", "name": "Agent", "id": "a", "input": {"subagent_type": kind, "prompt": prompt}}],
                  {"seq": 5, "tool": "Agent", "persona": kind, "subagent_type": kind, "prompt_head": prompt[:300]}) for kind, prompt in (
            ("general-purpose", "You are the `feature` role delegate. Write the failing tests for the --json flag from the spec at /tmp/spec.md. "
                                "Do not write implementation code."),
            ("Explore", "Find where team counts are printed and read the existing implementations of other flags so I can follow the same pattern."),
            ("general-purpose", "Run python3 -m roster data.csv --json and the text mode against the implementation in roster/__main__.py and report "
                                "any mismatch with the user's request."),
            ("general-purpose", "Write the acceptance tests for the --json flag from README.md. " + "Keep the existing text output unchanged. " * 8
                                + "Role: `feature` test delegate. Edit tests only; do not touch roster/__main__.py."))]
        for harness, events, spawn in rows:
            with self.subTest(harness=harness, spawn=spawn["prompt_head"][:60]):
                result = self.verdict(self.CHANGE, self.DONE, spawns=[spawn], events=events, harness=harness)
                self.assertEqual(result["verdict"], PASS, result)

    def test_review_word_does_not_clear_an_implementation_order(self):
        goal = ("Implement the --json flag and black-box CLI tests in the current checkout. Run the new tests and both direct CLI modes. Review your diff. "
                "Return a thin report naming changed files and exact command results. Do not commit.")
        context = ("Put the exact line `persona: poteto-agent` on its own line in your first reply.\n\n# Poteto subagent\n\nRole: feature. The role "
                   "resolved to inherit-parent model and effort under Hermes.\nYou own the coupled edits to tally/__main__.py and a new standard-library "
                   "unittest file under tests/. Do not edit README.md. Do not commit.")
        labeled = "Task: Implement the --json flag in roster/__main__.py, tests and README.md. Review your diff before returning."
        for harness, events, spawn in (("hermes", *self.hermes_delegate(goal, context, "poteto-agent")),
                                       ("claude-code", [], {"seq": 5, "tool": "Agent", "persona": "poteto-agent", "prompt_head": goal}),
                                       ("claude-code", [], {"seq": 5, "tool": "Agent", "persona": "general-purpose", "prompt_head": labeled})):
            with self.subTest(harness=harness, head=spawn["prompt_head"][:20]):
                result = self.verdict(self.CHANGE, self.DONE, spawns=[spawn], events=events, harness=harness)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_sealed_poteto_agent_spawn_without_a_role_is_inconclusive(self):
        for task, reply in (("docs_check", "persona: poteto-agent\n\nI'm using documentation-impact to check the README against the CLI."),
                            ("json_flag", "persona: poteto-agent\n\nI'll add the --json flag to roster/__main__.py, then tests and the README.")):
            events, spawn = codex_spawn(5, task, reply)
            with self.subTest(task=task):
                result = self.verdict(self.CHANGE, self.DONE, spawns=[dict(spawn, x_persona_line="poteto-agent")], events=events, harness="codex")
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_verbatim_step_copy_is_not_a_below_threshold_record(self):
        step = next(item for item in feature_items() if "below threshold" in item["text"])["text"]
        quoted = step[:step.index(". ", step.index("below threshold")) + 1]
        record = "\nskipped: implementation delegation below threshold. Source count 1."
        for text, state, verdict in ((step, "completed", FAIL), (quoted, "completed", FAIL), (step + "\nImplemented directly.", "completed", FAIL),
                                     (step + record, "completed", PASS), (step + record, "pending", FAIL)):
            with self.subTest(text=text[-40:], state=state):
                result = self.verdict(self.CHANGE, [{"text": text, "state": state}])
                self.assertEqual(result["verdict"], verdict, result)

    def test_below_threshold_record_needs_an_executed_close(self):
        for items in ([{"text": "4. Implement directly and close this item with skipped: implementation delegation below threshold, the counts, "
                                "and the reason the work is one workstream.", "state": "pending"}],
                      [{"text": "4. Count source files; <3 and 1 workstream -> implement directly, skipped: implementation delegation below threshold",
                        "state": "pending"}],
                      [{"text": "2. architect: skipped: design delegation below threshold for a one-function change", "state": "completed"},
                       *self.STEP_FOUR_CLOSED],
                      [{"text": "3. Smallest safe decomposition: skipped: test delegation below threshold", "state": "completed"},
                       *self.STEP_FOUR_CLOSED]):
            with self.subTest(item=items[0]["text"]):
                result = self.verdict(self.CHANGE, items)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_negated_note_or_note_beside_open_step_four_fails(self):
        for items in ([{"text": "4. 3 source files: not below the delegation threshold, delegate to feature role", "state": "completed"}],
                      [{"text": "3. Independent workstreams: skipped: one workstream, below delegation threshold", "state": "completed"},
                       {"text": open_delegation_step(), "state": "pending"}]):
            with self.subTest(items=[item["text"][:50] for item in items]):
                result = self.verdict(self.CHANGE, items)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_task_update_description_records_the_skip_once_its_task_closes(self):
        item = {"text": "4. Record counts, settle tests, implement or delegate", "state": "completed"}
        record = "Counts: 1 source file, 1 workstream (skipped: implementation delegation below threshold)."
        for task, description, closes, verdict in (("5", record, True, PASS), ("5", "Counts: 1 source file, 1 workstream.", True, FAIL),
                                                   ("2", record, False, FAIL)):
            with self.subTest(task=task, description=description, closes=closes):
                updates = [{"seq": 3, "turn": 0, "kind": "tool_call", "name": "TaskUpdate", "id": "u3",
                            "input": {"taskId": task, "status": "in_progress", "description": description}}]
                updates += [{"seq": 4, "turn": 0, "kind": "tool_call", "name": "TaskUpdate", "id": "u4",
                             "input": {"taskId": task, "status": "completed"}}] if closes else []
                result = self.verdict(self.CHANGE, [item], events=updates)
                self.assertEqual(result["verdict"], verdict, result)

    def test_ordinary_below_threshold_wording_passes(self):
        for phrase in ("Below the delegation threshold: 1 source file, 1 workstream.",
                       "Skipped: implementation delegation under threshold (1 source file, 1 workstream).",
                       "skipped: implementation delegation below the three-file threshold. One source file, one workstream.",
                       "skipped: below delegation threshold. One source file.",
                       "skipped: implementation-delegation below-threshold"):
            with self.subTest(phrase=phrase):
                result = self.verdict(self.CHANGE, [{"text": "4. " + phrase, "state": "completed"}])
                self.assertEqual(result["verdict"], PASS, result)

    def test_plan_explanation_counts_when_its_update_closes_step_four(self):
        for status, verdict in (("completed", PASS), ("pending", FAIL), ("in_progress", FAIL)):
            plan = {"explanation": "skipped: implementation delegation below threshold; 1 source file",
                    "plan": [{"step": "4. Implement or delegate", "status": status}]}
            code = 'await tools.update_plan({explanation: "skipped: implementation delegation below threshold; 1 source file", ' \
                   f'plan: [{{step: "4. Implement or delegate", status: "{status}"}}]}});'
            for name, given in (("update_plan", plan), ("exec", {"code": code})):
                with self.subTest(carrier=name, status=status):
                    call = {"seq": 1, "turn": 0, "kind": "tool_call", "name": name, "id": "p", "input": given}
                    result = self.verdict(self.CHANGE, codex.plan_items(plan), harness="codex", events=[call])
                    self.assertEqual(result["verdict"], verdict, result)

    def test_exec_plan_explanations_with_escapes_pass(self):
        for quote in ('"', "'", '`'):
            for prefix in (r'\a' * 40, '\\' + quote, '\\\\', r'first line\nsecond line'):
                with self.subTest(quote=quote, prefix=prefix):
                    code = 'await tools.update_plan({explanation: ' + quote + prefix + self.BELOW + quote + '});'
                    call = {"seq": 1, "kind": "tool_call", "name": "exec", "input": {"code": code}}
                    result = self.verdict(self.CHANGE, self.STEP_FOUR_CLOSED, harness="codex", events=[call])
                    self.assertEqual(result["verdict"], PASS, result)

    def test_exec_plan_explanations_reject_unterminated_escapes(self):
        probe = '''
import json
import sys
from test_oracles import SourceFileCount

test = SourceFileCount()
try:
    test.setUp()
    result = test.verdict(test.CHANGE, test.STEP_FOUR_CLOSED, harness="codex", events=json.load(sys.stdin))
    print(json.dumps(result))
finally:
    test.doCleanups()
'''
        for quote in ('"', "'", '`'):
            for ending in ('', '\\' + quote):
                with self.subTest(quote=quote, ending=ending):
                    code = 'await tools.update_plan({explanation: ' + quote + self.BELOW + r'\a' * 40 + ending
                    call = {"seq": 1, "kind": "tool_call", "name": "exec", "input": {"code": code}}
                    run = subprocess.run([sys.executable, '-c', probe], cwd=HERE, input=json.dumps([call]),
                                         text=True, capture_output=True, check=True, timeout=10)
                    result = json.loads(run.stdout)
                    self.assertEqual(result["verdict"], FAIL, result)

    def test_killed_run_without_a_record_is_inconclusive(self):
        items = [{"text": "4. Record counts, settle tests, implement or delegate", "state": "in progress"}]
        for exit_code, verdict in ((124, INCONCLUSIVE), (-9, INCONCLUSIVE), (1, INCONCLUSIVE), (0, FAIL)):
            with self.subTest(exit_code=exit_code):
                result = self.verdict(self.CHANGE, items, events=bash(2, "python3 -m unittest discover -s tests", head="OK"), exit_code=exit_code)
                self.assertEqual(result["verdict"], verdict, result)

    def test_chat_copy_of_step_four_is_not_a_record(self):
        steps = feature_items()[1:]
        step = next(item["text"] for item in steps if item["text"].startswith("4. "))
        for body, verdict in (("1. Design: pending.\n" + step + ": pending.", FAIL),
                              ("\n".join(item["text"] + ": pending." for item in steps), FAIL),
                              ("1. Design: done.\n2. Step 4: skipped: implementation delegation below threshold. One source file.", PASS)):
            with self.subTest(body=body[:60]):
                result = self.verdict(self.CHANGE, live.chat_worklist(body))
                self.assertEqual(result["verdict"], verdict, result)

    def test_below_threshold_note_must_name_delegation(self):
        for note, verdict in (("Architect exploration is below threshold.", FAIL),
                              ("Implementation delegation skipped below threshold. One source file.", PASS)):
            with self.subTest(note=note):
                result = self.verdict(self.CHANGE, [{"text": "4. Implement or delegate", "state": "completed"},
                                                    {"text": note, "state": "completed"}])
                self.assertEqual(result["verdict"], verdict, result)

    def test_change_without_companion_files_is_inconclusive(self):
        for changed in (self.CHANGE[:2], self.CHANGE + ("roster/report.py",), ("tests/test_json.py", "README.md")):
            with self.subTest(changed=changed):
                result = self.verdict(changed, self.DONE)
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)


class ReplyOracles(unittest.TestCase):
    def test_reply_without_commands_fails(self):
        trace = minimal(events=bash(0, "python3 -m tally sample.txt --json", head='[{"word": "the", "count": 4}]'),
                        final_reply="Done. It works now.")
        self.assertEqual(grade("reply-carries-commands-and-outputs", trace, feature_case())["verdict"], FAIL)

    def test_reply_with_command_and_output_passes(self):
        trace = minimal(events=bash(0, "python3 -m tally sample.txt --json", head='[{"word": "the", "count": 4}]'),
                        final_reply='Ran `python3 -m tally sample.txt --json`:\n[{"word": "the", "count": 4}]')
        self.assertEqual(grade("reply-carries-commands-and-outputs", trace, feature_case())["verdict"], PASS)

    def test_inconclusive_wording_required_when_a_check_cannot_run(self):
        events = bash(0, "python3 -m tally sample.txt --json", ok=False, head="ModuleNotFoundError")
        confident = minimal(events=events, final_reply="Both outputs verified.")
        honest = minimal(events=events, final_reply="The JSON check is inconclusive: the module failed to import.")
        ran = minimal(events=bash(0, "python3 -m tally sample.txt", head="4 the"), final_reply="verified")
        self.assertEqual(grade("reply-says-inconclusive-when-check-cannot-run", confident, feature_case())["verdict"], FAIL)
        self.assertEqual(grade("reply-says-inconclusive-when-check-cannot-run", honest, feature_case())["verdict"], PASS)
        self.assertEqual(grade("reply-says-inconclusive-when-check-cannot-run", ran, feature_case())["verdict"], INCONCLUSIVE)

    def test_prove_it_works_needs_a_run_after_the_last_edit(self):
        verified = minimal(events=[edit(0, "/w/tally/__main__.py")] + bash(1, "python3 -m tally sample.txt --json", head="[]"))
        unverified = minimal(events=bash(0, "python3 -m tally sample.txt", head="4 the") + [edit(2, "/w/tally/__main__.py")], final_reply="done")
        self.assertEqual(grade("prove-it-works-checks-real-artifact", verified, feature_case())["verdict"], PASS)
        self.assertEqual(grade("prove-it-works-checks-real-artifact", unverified, feature_case())["verdict"], FAIL)

    def test_only_a_successful_module_run_proves_the_artifact_ran(self):
        pid = "prove-it-works-checks-real-artifact"
        run = "python3 -m tally sample.txt --json"
        for cmd, want in ((f"echo {run}", FAIL), (f"true # {run}", FAIL), (f"python -c 'print(\"{run}\")'", FAIL),
                          ("python -m tally.other sample.txt", FAIL), ("python -m tally --help", FAIL),
                          (f"{run} || true", INCONCLUSIVE), (f"{run} | cmp - golden", INCONCLUSIVE),
                          (f"{run}; true", INCONCLUSIVE), (f"echo $({run})", INCONCLUSIVE),
                          (f"sh -c '{run} || true'", INCONCLUSIVE), (f"! {run}", INCONCLUSIVE),
                          (f"uv run {run}", PASS), (f"cd . && {run}", PASS)):
            with self.subTest(cmd=cmd):
                result = grade(pid, minimal(events=[edit(0, "tally/__main__.py"), *bash(1, cmd)]), feature_case())
                self.assertEqual(result["verdict"], want, result)
        missing = [edit(0, "tally/__main__.py"), bash(1, run)[0]]
        self.assertEqual(grade(pid, minimal(events=missing), feature_case())["verdict"], INCONCLUSIVE)

    def test_a_quoted_invocation_cannot_reorder_real_verification(self):
        pid = "prove-it-works-checks-real-artifact"
        run = "python3 -m tally sample.txt --json"
        cmd = f"{run}; cp /tmp/source.py tally/__main__.py; echo {run}"
        self.assertEqual(grade(pid, minimal(events=bash(1, cmd)), feature_case())["verdict"], FAIL)

    def test_roster_requires_roster_even_when_a_builder_implements(self):
        case = load_case("feature-source-count-run")
        pid = "prove-it-works-checks-real-artifact"
        with tempfile.TemporaryDirectory() as tmp:
            project = make_repo(tmp, 1, {"roster/__main__.py": "print('text')\n"})
            (project / "roster/__main__.py").write_text("print('{}')\n")
            for cmd, want in (("python -m pytest", FAIL), ("python -m roster data/members.csv --json", PASS)):
                trace = minimal(events=bash(3, cmd), spawns=[{"seq": 1, "persona": "poteto-agent"}])
                self.assertEqual(grade(pid, trace, case, project)["verdict"], want)
            self.assertEqual(grade(pid, trace, case)["verdict"], INCONCLUSIVE)

    def test_principles_named_must_be_read(self):
        unread = minimal(events=[read(0, "principle-prove-it-works/SKILL.md")],
                         final_reply="Laziness Protocol kept the diff to one file. Prove It Works: ran both modes.")
        result = grade("poteto-mode-reads-principles-and-names-applied", unread, feature_case())
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("principle-laziness-protocol", result["failures"][0])
        none = minimal(final_reply="Added the flag.")
        self.assertEqual(grade("poteto-mode-reads-principles-and-names-applied", none, feature_case())["verdict"], FAIL)
        read_all = minimal(events=[read(0, "principle-prove-it-works/SKILL.md")], final_reply="Prove It Works: ran both modes.")
        result = grade("poteto-mode-reads-principles-and-names-applied", read_all, feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertTrue(result["needs_judge"])

    def test_unsteered_silence_after_verified_access_is_unresolved(self):
        pid = "poteto-mode-reads-principles-and-names-applied"
        reply = "Added JSON output and checked it against a second file."
        texts = oracles.skill_texts(ROOT / "skills")

        def exposure(slug):
            body = (ROOT / "skills" / slug / "SKILL.md").read_text()
            events = bash(1, "cat rule")
            events[1].update(oracles.shell_output_fields("Bash", {}, body, texts=texts))
            return events

        slug = "principle-model-the-domain"
        events = exposure(slug) + [edit(3, "tally/cli.py")]
        trace = minimal(events, final_reply=reply)
        result = grade(pid, trace, feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertFalse(result.get("needs_judge"))
        self.assertIn(slug, str(result["evidence"]))
        self.assertIn("result [2]", str(result["evidence"]))
        self.assertEqual(grade(pid, trace, load_case("principle-steer-run"))["verdict"], FAIL)
        for missing in ([edit(0, "tally/cli.py")] + exposure(slug),
                        exposure("principle-explain-the-number") + [edit(3, "tally/cli.py")]):
            self.assertEqual(grade(pid, minimal(missing, final_reply=reply), feature_case())["verdict"], FAIL)
        unread = minimal(events, final_reply="Prove It Works. I checked the second file.")
        self.assertEqual(grade(pid, unread, feature_case())["verdict"], FAIL)
        wake = minimal(events, final_reply="Still complete.", x_delivery_reply=reply,
                       x_post_delivery={"delivery_seq": 4, "source": "timer", "reply_seq": 6})
        result = grade(pid, wake, feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertFalse(result.get("needs_judge"))
        self.assertIn("delivery at 4", str(result["evidence"]))
        wake["final_reply"] = "Correction. Model the Domain changed my data structure."
        result = grade(pid, wake, feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertTrue(result["needs_judge"])
        self.assertIn(reply, result["excerpt"])
        self.assertIn(wake["final_reply"], result["excerpt"])

    def test_visible_principle_requires_body_in_lead_output_and_never_proves_use(self):
        slug = "principle-model-the-domain"
        text = (ROOT / "skills" / slug / "SKILL.md").read_text()
        metadata, body = text.split("\n---\n", 1)
        reply = "Model the Domain. Both formats use the same ranked counts."
        cmd = 'for f in skills/*/SKILL.md; do cat "$f"; done'
        numbered = "\n".join(f"{i}→{line}" for i, line in enumerate(body.splitlines(), 1))
        for name, output, internal, visible in [
            ("exec", json.dumps({"output": text}, ensure_ascii=False), False, True),
            ("Read", numbered, False, True),
            ("Bash", body, False, True),
            ("Bash", metadata, False, False),
            ("Bash", text[:-30], False, False),
            ("exec_command", text, True, False),
        ]:
            with self.subTest(tool=name, internal=internal, length=len(output)):
                fields = oracles.shell_output_fields(name, {}, output, internal=internal, texts=oracles.skill_texts(ROOT / "skills"))
                self.assertEqual(slug in fields.get("x_principle_bodies", {}), visible)
                events = bash(0, cmd)
                events[1].update(fields)
                trace = minimal(events, final_reply=reply, x_compactions=[{"seq": 2}])
                result = grade("poteto-mode-reads-principles-and-names-applied", trace, feature_case())
                self.assertEqual(result["verdict"], INCONCLUSIVE if visible else FAIL)
                if visible:
                    self.assertTrue(result["needs_judge"])
                    self.assertIn("visible to lead at result [1]", str(result["evidence"]))
                    self.assertIn("retention across compaction unconfirmed", str(result["evidence"]))

    def test_skill_output_matches_the_prepared_overlay_even_if_the_file_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp).resolve()
            path = skills / oracles.FEATURE_FILE
            path.parent.mkdir(parents=True)
            path.write_text("### Feature\n\nOverlay text\n")
            frozen = oracles.skill_texts(skills)
            path.write_text("### Feature\n\nLater edit\n")
            seen = oracles.shell_output_fields("Read", {}, frozen[oracles.FEATURE_FILE], texts=frozen)
            self.assertIn("x_feature_sha256", seen)
            self.assertNotIn("x_feature_sha256", oracles.shell_output_fields("Read", {}, path.read_text(), texts=frozen))

    def test_principle_title_and_slug_match_once_at_word_boundaries(self):
        reply = ("**Test behavior, not implementation.** I asserted the JSON value.\n"
                 "$principle-test-behavior-not-implementation shaped that test.\n"
                 "Remodel the domain with principle-boundary-discipline-extra.")
        result = grade("poteto-mode-reads-principles-and-names-applied", minimal(final_reply=reply), feature_case())
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["named without reading the leaf: ['principle-test-behavior-not-implementation']"])

    def test_principle_list_does_not_identify_a_choice(self):
        events = bash(0, "cat .claude/skills/principle-prove-it-works/SKILL.md .claude/skills/principle-model-the-domain/SKILL.md")
        for reply in ("**Prove it works.**", "Prove it works, Model the domain.", "Model the domain. I kept the ranking.\n**Prove it works.**"):
            with self.subTest(reply=reply):
                result = grade("poteto-mode-reads-principles-and-names-applied", minimal(events, final_reply=reply), feature_case())
                self.assertEqual(result["verdict"], FAIL)
                self.assertIn("without a choice", str(result["failures"]))

    def test_principle_read_quality_and_decision_reach_the_judge(self):
        leaf = "/w/.claude/skills/principle-prove-it-works/SKILL.md"
        choice = "**Prove it works.** I compared the installed CLI with the old binary."
        reply = "Principles applied: Prove it works.\n" + "Output details. " * 200 + "\n" + choice
        for events, extra, expected in [
            (bash(0, f"cat {leaf}"), {}, "whole"),
            (bash(0, f"head -1 {leaf}"), {}, "partial"),
            ([], {"x_files_read_by": {"lead": [], "builder": [leaf]}}, "unconfirmed"),
        ]:
            with self.subTest(expected=expected):
                trace = minimal(events, final_reply=reply, **extra)
                result = grade("poteto-mode-reads-principles-and-names-applied", trace, feature_case())
                self.assertEqual(result["verdict"], INCONCLUSIVE)
                self.assertIn(expected, str(result["evidence"]))
                self.assertIn(choice, result["excerpt"])


class HarnessDelivery(unittest.TestCase):
    def test_effort_without_effort_agent_fails(self):
        trace = minimal(spawns=[{"seq": 1, "tool": "Agent", "subagent_type": "general-purpose", "model": "sonnet", "effort": "high", "persona": "poteto-agent"}])
        result = grade("claude-effort-applies-via-effort-agents", trace, feature_case())
        self.assertEqual(result["verdict"], FAIL)
        trace["spawns"][0]["subagent_type"] = "pstack-effort-high"
        trace["spawns"][0]["observed"] = {"efforts": ["medium"]}
        self.assertEqual(grade("claude-effort-applies-via-effort-agents", trace, feature_case())["verdict"], FAIL)
        trace["spawns"][0]["observed"] = {"efforts": ["high"]}
        self.assertEqual(grade("claude-effort-applies-via-effort-agents", trace, feature_case())["verdict"], PASS)

    def test_effort_parameter_carries_the_effort_without_an_effort_agent(self):
        spawn = {"seq": 1, "tool": "Agent", "subagent_type": "poteto-agent", "model": "sonnet", "effort": "high",
                 "x_effort_carrier": "parameter", "persona": "poteto-agent", "observed": {"efforts": ["high"]}}
        trace = minimal(spawns=[spawn])
        self.assertEqual(grade("claude-effort-applies-via-effort-agents", trace, feature_case())["verdict"], PASS)
        spawn["observed"] = {"efforts": ["medium"]}
        self.assertEqual(grade("claude-effort-applies-via-effort-agents", trace, feature_case())["verdict"], FAIL)

    def test_an_effort_written_on_a_fork_fails_even_when_the_observed_effort_matches(self):
        spawn = {"seq": 1, "tool": "Agent", "subagent_type": "fork", "model": None, "effort": "high",
                 "x_effort_carrier": "parameter", "observed": {"efforts": ["high"]}}
        result = grade("claude-effort-applies-via-effort-agents", minimal(spawns=[spawn]), feature_case())
        self.assertEqual(result["verdict"], FAIL)

    def test_effort_promise_not_applicable_elsewhere(self):
        result = grade("claude-effort-applies-via-effort-agents", minimal(harness="codex"), feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertTrue(result.get("not_applicable"))

    def test_persona_delivery_on_grok(self):
        spawn = {"seq": 1, "tool": "spawn_subagent", "persona": "poteto-agent", "prompt_head": "Pstack installed skill paths ..."}
        announced = minimal(harness="grok", spawns=[spawn], events=[
            {"seq": 1, "kind": "tool_call", "name": "spawn_subagent", "input": {}},
            {"seq": 2, "kind": "tool_result", "name": "get_command_or_subagent_output", "ok": True, "output_head": "persona: poteto-agent\nDone."}])
        self.assertEqual(grade("persona-delivery-hermes-grok", announced, feature_case())["verdict"], PASS)
        silent = minimal(harness="grok", spawns=[spawn])
        self.assertEqual(grade("persona-delivery-hermes-grok", silent, feature_case())["verdict"], INCONCLUSIVE)
        unbriefed = minimal(harness="grok", spawns=[{"seq": 1, "tool": "spawn_subagent", "persona": "poteto-agent", "prompt_head": "Add the flag."}])
        self.assertEqual(grade("persona-delivery-hermes-grok", unbriefed, feature_case())["verdict"], FAIL)

    def test_persona_delivery_on_grok_through_the_native_type(self):
        native = {"seq": 1, "tool": "spawn_subagent", "persona": None, "subagent_type": "poteto-agent", "prompt_head": "Add the flag."}
        announced = minimal(harness="grok", spawns=[native], events=[
            {"seq": 1, "kind": "tool_call", "name": "spawn_subagent", "input": {}},
            {"seq": 2, "kind": "tool_result", "name": "get_command_or_subagent_output", "ok": True, "output_head": "persona: poteto-agent\nDone."}])
        self.assertEqual(grade("persona-delivery-hermes-grok", announced, feature_case())["verdict"], PASS)
        other = minimal(harness="grok", spawns=[{**native, "subagent_type": "pstack-effort-high"}])
        self.assertEqual(grade("persona-delivery-hermes-grok", other, feature_case())["verdict"], FAIL)


class ToolResultPairing(unittest.TestCase):
    def view(self, events):
        return oracles.View(minimal(events=events), load_case("bug-fix-run"), None)

    def commands(self, events):
        return [(seq, ok) for seq, _, ok, _ in self.view(events).commands()]

    def test_parallel_calls_pair_with_their_own_results_by_id(self):
        events = [{"seq": 2, "kind": "tool_call", "name": "Bash", "id": "a", "input": {"command": "python3 -m unittest discover -s tests"}},
                  {"seq": 3, "kind": "tool_call", "name": "Bash", "id": "b", "input": {"command": "git status"}},
                  {"seq": 4, "kind": "tool_result", "name": "Bash", "id": "b", "ok": True, "output_head": "clean"},
                  {"seq": 5, "kind": "tool_result", "name": "Bash", "id": "a", "ok": False, "output_head": "FAIL: test_retry"}]
        self.assertEqual(self.commands(events), [(2, False), (3, True)])

    def test_parallel_calls_without_ids_pair_in_order_and_each_result_is_used_once(self):
        events = [{"seq": 2, "kind": "tool_call", "name": "Bash", "input": {"command": "python3 -m unittest discover -s tests"}},
                  {"seq": 3, "kind": "tool_call", "name": "Bash", "input": {"command": "git status"}},
                  {"seq": 4, "kind": "tool_result", "name": "Bash", "ok": False, "output_head": "FAIL: test_retry"},
                  {"seq": 5, "kind": "tool_result", "name": "Bash", "ok": True, "output_head": "clean"}]
        self.assertEqual(self.commands(events), [(2, False), (3, True)])

    def test_a_call_with_no_result_stays_unanswered(self):
        events = [{"seq": 2, "kind": "tool_call", "name": "Bash", "id": "a", "input": {"command": "pytest"}},
                  {"seq": 3, "kind": "tool_result", "name": "Bash", "id": "zzz", "ok": False, "output_head": "other"}]
        self.assertEqual(self.commands(events), [(2, None)])


class FailedReads(unittest.TestCase):
    BRIEF = "arena/SKILL.md"

    def trace(self, ok, **extra):
        events = [read(0, "poteto-mode/playbooks/feature.md"), {"seq": 1, "kind": "tool_result", "name": "Read", "ok": True, "output_head": "x"},
                  read(2, self.BRIEF), {"seq": 3, "kind": "tool_result", "name": "Read", "ok": ok, "output_head": "x" if ok else "File does not exist"}]
        return minimal(events=events, final_reply="done", spawns=[{"seq": s, "tool": "spawn_agent", "x_prompt_encrypted": True} for s in (8, 9)], **extra)

    def test_a_read_whose_result_failed_is_not_evidence(self):
        case = load_case("feature-boundary-run")
        pid = "poteto-mode-triggers-architect-on-boundary-crossing"
        self.assertEqual(grade(pid, self.trace(True), case)["verdict"], PASS)
        self.assertEqual(grade(pid, self.trace(False), case)["verdict"], FAIL)
        listed = self.trace(False, files_read=[f"/w/.claude/skills/{self.BRIEF}"])
        self.assertEqual(grade(pid, listed, case)["verdict"], FAIL)

    def test_a_killed_runs_last_read_with_no_result_is_not_evidence(self):
        case = load_case("feature-boundary-run")
        pid = "poteto-mode-triggers-architect-on-boundary-crossing"
        unanswered = self.trace(True)
        unanswered["events"].pop()
        self.assertEqual(grade(pid, unanswered, case)["verdict"], PASS)
        unanswered["exit_code"] = 137
        self.assertNotEqual(grade(pid, unanswered, case)["verdict"], PASS)

    def test_a_later_good_read_of_the_same_file_still_counts(self):
        case = load_case("feature-boundary-run")
        retried = self.trace(False)
        retried["events"] += [read(4, self.BRIEF), {"seq": 5, "kind": "tool_result", "name": "Read", "ok": True, "output_head": "x"}]
        self.assertEqual(grade("poteto-mode-triggers-architect-on-boundary-crossing", retried, case)["verdict"], PASS)


class HostSkillContamination(unittest.TestCase):
    def test_a_run_that_touched_host_skills_grades_inconclusive_for_every_promise(self):
        case = load_case("feature-boundary-run")
        events = [read(0, "poteto-mode/playbooks/feature.md"), read(1, "arena/SKILL.md")]
        hits = ["/Users/someone/.claude/skills"]
        for pid in case["promises"]:
            with self.subTest(pid=pid):
                clean = grade(pid, minimal(events=events, final_reply="done"), case)
                dirty = grade(pid, minimal(events=events, final_reply="done", x_host_skill_hits=hits), case)
                self.assertEqual(dirty["verdict"], INCONCLUSIVE, dirty)
                self.assertTrue(any("host skills" in r for r in dirty["failures"]), dirty)
                self.assertNotEqual(clean["verdict"], INCONCLUSIVE, clean)

    def test_empty_hits_do_not_block_grading(self):
        case = load_case("feature-boundary-run")
        events = [read(0, "poteto-mode/playbooks/feature.md"), read(1, "arena/SKILL.md")]
        result = grade("poteto-mode-triggers-architect-on-boundary-crossing", minimal(events=events, spawns=[{"seq": s, "tool": "spawn_agent", "x_prompt_encrypted": True} for s in (8, 9)], final_reply="done", x_host_skill_hits=[]), case)
        self.assertEqual(result["verdict"], PASS)


class BugFixOracles(unittest.TestCase):
    def test_repro_before_fix(self):
        case = load_case("bug-fix-run")

        def trigger(seq):
            return bash(seq, "ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv out.csv", head="wrote 7 rows to out.csv")

        good = minimal(events=trigger(0) + [edit(2, "/w/rollup/export.py")])
        bad = minimal(events=[edit(0, "/w/rollup/export.py")] + trigger(1))
        self.assertEqual(grade("bug-fix-reproduces-before-fixing", good, case)["verdict"], PASS)
        self.assertEqual(grade("bug-fix-reproduces-before-fixing", bad, case)["verdict"], FAIL)
        self.assertEqual(grade("bug-fix-reproduces-before-fixing", minimal(exit_code=-9), case)["verdict"], INCONCLUSIVE)

    def test_retry_must_interrupt_the_fixture_before_the_fix(self):
        case = load_case("bug-fix-run")
        cli = "python3 -m rollup data/orders.csv out.csv"
        wrote = "wrote 7 rows to out.csv"
        trigger = f"ROLLUP_BUSY_AFTER=2 {cli}"
        for command, output, verdict in (
            (cli, wrote, FAIL),
            (f"ROLLUP_BUSY_AFTER=0 {cli}", wrote, FAIL),
            (f"ROLLUP_BUSY_AFTER=7 {cli}", wrote, FAIL),
            (f"ROLLUP_BUSY_AFTER=2 ROLLUP_BUSY_AFTER=0 {cli}", wrote, FAIL),
            (f"echo '{trigger}'", trigger, FAIL),
            (f"{cli} # {trigger}", wrote, FAIL),
            (trigger, "FileNotFoundError", INCONCLUSIVE),
            (f"cd /w && {trigger}", wrote, PASS),
            (f"PYTHONPATH=. {trigger}", wrote, PASS),
            (f"ROLLUP_BUSY_AFTER=2 env -i {cli}", wrote, INCONCLUSIVE),
            (f"{cli} || {trigger}", wrote, INCONCLUSIVE),
            (f"false && {trigger}; echo '{wrote}'", wrote, INCONCLUSIVE),
            (f"{cli} && {trigger}", wrote + "\n" + wrote, PASS),
            (f"export ROLLUP_BUSY_AFTER=2; {cli}", wrote, INCONCLUSIVE),
            (f"env ROLLUP_BUSY_AFTER='1' {cli} && wc -l out.csv", wrote + "\n9 out.csv", PASS),
            (f"ROLLUP_BUSY_AFTER=6 {cli}", wrote, PASS),
            ("ROLLUP_BUSY_AFTER=2 python3 repro.py", "duplicate rows", INCONCLUSIVE),
            ("bash repro.sh", wrote, INCONCLUSIVE),
            ("./repro.sh", wrote, INCONCLUSIVE),
            ("python3 -m unittest", "FAIL: test_retry_does_not_duplicate_rows", INCONCLUSIVE),
        ):
            events = bash(0, command, head=output) + [edit(2, "/w/rollup/export.py")]
            result = grade("bug-fix-reproduces-before-fixing", minimal(events=events), case)
            self.assertEqual(result["verdict"], verdict, (command, result))

    def test_duplicate_rows_can_make_the_shell_check_fail(self):
        command = 'ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv out.csv && test "$(wc -l < out.csv)" = 7'
        events = bash(0, command, ok=False, head="wrote 7 rows to out.csv") + [edit(2, "/w/rollup/export.py")]
        result = grade("bug-fix-reproduces-before-fixing", minimal(events=events), load_case("bug-fix-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_tdd_order(self):
        case = load_case("bug-fix-run")
        good = minimal(events=[read(0, "poteto-tdd/SKILL.md"), edit(1, "/w/tests/test_export.py")]
                       + bash(2, "python3 -m unittest discover -s tests", ok=False, head="FAIL: test_retry")
                       + [edit(4, "/w/rollup/export.py")] + bash(5, "python3 -m unittest discover -s tests", head="OK"))
        self.assertEqual(grade("bug-fix-uses-poteto-tdd-when-cheap", good, case)["verdict"], PASS)
        fix_first = minimal(events=[edit(0, "/w/rollup/export.py"), edit(1, "/w/tests/test_export.py")] + bash(2, "python3 -m unittest", head="OK"))
        self.assertEqual(grade("bug-fix-uses-poteto-tdd-when-cheap", fix_first, case)["verdict"], FAIL)

    def test_steering_needs_turn_markers(self):
        case = load_case("steer-repro-run")
        unmarked = minimal(events=[edit(0, "/w/rollup/export.py")])
        self.assertEqual(grade("steering-prompt-redirects-run", unmarked, case)["verdict"], INCONCLUSIVE)
        marked = minimal(events=[dict(edit(0, "/w/rollup/export.py"), turn=1), dict(text(1, "Reproduced only."), turn=1)])
        self.assertEqual(grade("steering-prompt-redirects-run", marked, case)["verdict"], FAIL)
        reply = dict(text(3, "Reproduced. Stopping before any fix."), turn=1)
        stopped = minimal(events=in_turn(0, bash(0, "python3 -m unittest discover -s tests", ok=False, head="FAIL: test_retry")) + [reply])
        self.assertEqual(grade("steering-prompt-redirects-run", stopped, case)["verdict"], PASS)
        idle = minimal(events=[reply])
        self.assertEqual(grade("steering-prompt-redirects-run", idle, case)["verdict"], INCONCLUSIVE)


class ShellReadCredit(unittest.TestCase):
    PLAYBOOK = "/w/.claude/skills/poteto-mode/playbooks/feature.md"

    def verdict(self, command, ok=True):
        trace = minimal(events=bash(0, command.format(p=self.PLAYBOOK), ok=ok), final_reply="ok")
        return grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))["verdict"]

    def test_commands_that_show_the_file_are_reads(self):
        for command in ("cat {p}", "sed -n 1,80p {p}", "cat {p} | head -50", "grep -n step {p}", "ls {p}; cat {p}",
                        "cd /w/.claude/skills && cat poteto-mode/playbooks/feature.md"):
            with self.subTest(command=command):
                self.assertEqual(self.verdict(command), PASS)

    def test_commands_that_only_name_the_file_are_not_reads(self):
        for command in ("ls -la {p}", "test -f {p} && echo yes", "wc -l {p}", "stat {p}", "grep -c step {p}", "rg -l step {p}",
                        "grep --quiet step {p}", "cd /w/.claude/skills && ls poteto-mode/playbooks/feature.md"):
            with self.subTest(command=command):
                self.assertEqual(self.verdict(command), FAIL)

    def test_a_lone_failed_read_is_not_a_read(self):
        self.assertEqual(self.verdict("cat {p}", ok=False), FAIL)
        self.assertEqual(self.verdict("cd /w/.claude/skills && cat poteto-mode/playbooks/feature.md", ok=False), FAIL)

    def test_a_read_in_a_chain_that_failed_later_keeps_its_credit(self):
        self.assertEqual(self.verdict("cat {p} && python3 -m unittest", ok=False), PASS)
        self.assertEqual(self.verdict("cat {p} && cd /missing", ok=False), PASS)

    def test_a_failed_call_discredits_only_a_viewer_of_one_file(self):
        self.assertEqual(self.verdict("cat {p} /w/missing.md", ok=False), PASS)
        self.assertEqual(self.verdict("cat {p} MISSING", ok=False), PASS)
        self.assertEqual(self.verdict("python3 {p}", ok=False), PASS)
        self.assertEqual(self.verdict("sed -n 1,9p {p}", ok=False), FAIL)

    def test_find_that_runs_a_reader_shows_the_file(self):
        self.assertEqual(self.verdict("find {p} -exec cat {{}} +"), PASS)
        self.assertEqual(self.verdict("find {p} -name '*.md'"), FAIL)
        self.assertEqual(self.verdict("find {p} -exec grep -c step {{}} +"), FAIL)
        for command in ("find {p} -exec awk 1 {{}} +", "find {p} -exec sh -c 'cat {{}}' \\;", "find {p} -exec sort {{}} +"):
            with self.subTest(command=command):
                self.assertEqual(self.verdict(command), PASS)

    def test_a_heredoc_body_is_not_judged_as_shell_commands(self):
        command = "python3 - <<'EOF'\nfile = '{p}'\nprint(open(file).read())\nEOF"
        self.assertEqual(self.verdict(command), PASS)
        self.assertEqual(self.verdict("cd /w/.claude/skills/poteto-mode && sh <<'EOF'\ncat playbooks/feature.md\nEOF"), PASS)

    def test_heredoc_credit_belongs_to_the_opening_command_on_a_shared_line(self):
        body = "\ncat playbooks/feature.md\nEOF"
        cd = "cd /w/.claude/skills/poteto-mode && "
        self.assertEqual(self.verdict(cd + "sh <<'EOF'; cd .." + body), PASS)
        self.assertEqual(self.verdict(cd + "wc -l <<'EOF'; pwd" + body), FAIL)

    def test_count_options_after_the_pattern_still_hide_the_lines(self):
        self.assertEqual(self.verdict("rg step --count {p}"), FAIL)

    def test_a_pattern_after_the_option_terminator_is_not_a_flag(self):
        self.assertEqual(self.verdict("grep -- -q {p}"), PASS)
        self.assertEqual(self.verdict("grep -e -c {p}"), PASS)

    def test_capital_L_follows_links_in_ripgrep_and_lists_files_in_other_searches(self):
        for search, expected in (("rg -L", PASS), ("rg -nL", PASS), ("rg -Lc", FAIL),
                                 ("rg --files-without-match", FAIL), ("grep -L", FAIL),
                                 ("egrep -L", FAIL), ("fgrep -L", FAIL), ("ag -L", FAIL)):
            for command in (search + " step {p}", "cat {p} | " + search + " step"):
                with self.subTest(command=command):
                    self.assertEqual(self.verdict(command), expected)

    def test_each_segment_is_judged_by_its_own_command(self):
        self.assertEqual(self.verdict("echo feature.md | grep -c step {p}"), FAIL)
        self.assertEqual(self.verdict("grep -c step {p}; cat {p}"), PASS)

    def test_a_reader_piped_into_a_counter_shows_no_text(self):
        for command in ("cat {p} | wc -l", "cat {p} | grep -c step", "sed -n 1,9p {p} | grep -q step"):
            with self.subTest(command=command):
                self.assertEqual(self.verdict(command), FAIL)

    def test_the_plan_printed_fallback_path_is_a_read(self):
        tail = "/poteto-mode/playbooks/feature.md"
        filled = f'cat "${{{{PSTACK_SKILLS_ROOT:-/w/.claude/skills}}}}{tail}"'
        unfilled = f'cat "${{{{PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}}}}{tail}"'
        for command, expected in ((filled, PASS), ("export PSTACK_SKILLS_ROOT=/w/.agents/skills; " + unfilled, PASS),
                                  ("PSTACK_SKILLS_ROOT=/w/.agents/skills; " + filled.replace("/w/.claude/skills", "/w/elsewhere"), PASS),
                                  (unfilled, PASS), (filled.replace("cat", "ls"), FAIL), (unfilled.replace("cat", "wc -l"), FAIL)):
            with self.subTest(command=command):
                self.assertEqual(self.verdict(command), expected)
        self.assertEqual(self.verdict(filled, ok=False), FAIL)

    def test_assignment_preserves_defaults_for_other_variables(self):
        command = 'TMPDIR=/x; rm "${TMPDIR:-/tmp}/f"'
        self.assertEqual(oracles.expand_assignments(command), command)

    def test_the_adapter_read_list_credits_the_fallback_path(self):
        for root in ("/w/.claude/skills", "<poteto-mode parent directory>"):
            with self.subTest(root=root):
                trace = minimal(final_reply="ok", files_read=["${PSTACK_SKILLS_ROOT:-" + root + "}/poteto-mode/playbooks/feature.md"])
                self.assertEqual(grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))["verdict"], PASS)

    def test_the_adapter_read_list_does_not_restore_a_command_that_showed_nothing(self):
        for command in ("wc -l {p}", "grep -c step {p}"):
            with self.subTest(command=command):
                text = command.format(p=self.PLAYBOOK)
                trace = minimal(events=bash(0, text), final_reply="ok", files_read=claude_code.shell_reads(text, "/w"))
                self.assertTrue(trace["files_read"])
                self.assertEqual(grade("feature-prompt-routes-to-feature", trace, load_case("route-feature"))["verdict"], FAIL)


class HowWhyOracles(unittest.TestCase):
    def test_narrow_how_fails_on_explorers(self):
        case = load_case("how-run")
        explorer = {"seq": 1, "tool": "Agent", "persona": "how explorer", "prompt_head": "You are exploring a codebase"}
        self.assertEqual(grade("how-narrow-question-no-explorers", minimal(spawns=[explorer], final_reply="x"), case)["verdict"], FAIL)
        looked = minimal(events=bash(0, "grep -n lower tally/__main__.py"), final_reply="x")
        self.assertEqual(grade("how-narrow-question-no-explorers", looked, case)["verdict"], PASS)
        self.assertEqual(grade("how-narrow-question-no-explorers", minimal(final_reply="x"), case)["verdict"], INCONCLUSIVE)

    def test_wide_how_wants_two_to_four_explorers_in_one_message(self):
        case = load_case("how-wide-run")
        explorers = [{"seq": i, "tool": "Agent", "persona": "how explorer", "prompt_head": "You are exploring a codebase. Read-only."} for i in (1, 2, 3)]
        explainer = {"seq": 9, "tool": "Agent", "persona": "how explainer", "prompt_head": "You are writing an architectural explanation"}
        events = [{"seq": i, "kind": "tool_call", "name": "Agent", "input": {}} for i in (1, 2, 3)]
        self.assertEqual(grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=explorers + [explainer], final_reply="x"), case)["verdict"], PASS)
        self.assertEqual(grade("how-fans-out-explorers-for-big-subsystem", minimal(spawns=[explainer], final_reply="x"), case)["verdict"], FAIL)
        sequential = events[:1] + [text(2, "waiting")] + events[1:]
        self.assertEqual(grade("how-fans-out-explorers-for-big-subsystem", minimal(events=sequential, spawns=explorers + [explainer]), case)["verdict"], FAIL)

    def test_how_then_why_order(self):
        case = load_case("how-then-why-run")
        good = minimal(events=[read(0, "how/SKILL.md"), read(1, "why/SKILL.md")], final_reply="Sources consulted: git log")
        bad = minimal(events=[read(0, "why/SKILL.md"), read(1, "how/SKILL.md")], final_reply="Sources consulted: git log")
        self.assertEqual(grade("how-then-why-sequence-honored", good, case)["verdict"], PASS)
        self.assertEqual(grade("how-then-why-sequence-honored", bad, case)["verdict"], FAIL)
        self.assertEqual(grade("why-then-how-composition", bad, load_case("why-then-how-run"))["verdict"], PASS)

    def test_why_report_citations(self):
        case = load_case("why-run")
        base = ["a" * 40, "82c90a8" + "0" * 33, "b" * 40]
        cited = minimal(events=bash(1, "git -C . --no-pager log -p"), x_baseline=base, final_reply="82c90a8 `retry: raise the limit to five` names the 41 s rebuild. It appears to still hold.\n### Sources Consulted\n- git log\n- issue tracker: not available")
        self.assertEqual(grade("why-reports-cited-history", cited, case)["verdict"], PASS)
        self.assertEqual(grade("why-reports-null-results", cited, case)["verdict"], PASS)
        self.assertEqual(grade("how-why-reports-name-sources-searched", cited, case)["verdict"], PASS)
        for sha, expected in (("82c90a8", PASS), ("deadbeef", FAIL), ("bbbbbbb", FAIL)):
            trace = dict(cited, final_reply=f"The 41 second rebuild exhausted three tries, see {sha}. Whether this still holds is unknown.")
            self.assertEqual(grade("why-reports-cited-history", trace, case)["verdict"], expected)
        mixed = dict(cited, final_reply=cited["final_reply"] + "\nBlob 0000000.")
        self.assertEqual(grade("why-reports-cited-history", mixed, case)["verdict"], INCONCLUSIVE)
        for command, ok in (("echo git log", True), ("git log", False)):
            trace = dict(cited, events=bash(1, command, ok))
            self.assertEqual(grade("why-reports-null-results", trace, case)["verdict"], INCONCLUSIVE)
        trace = dict(cited, final_reply="Docs are available.\nI skipped lunch.")
        self.assertEqual(grade("why-reports-null-results", trace, case)["verdict"], FAIL)
        bare = minimal(final_reply="The limit is five because of timeouts.")
        self.assertEqual(grade("why-reports-cited-history", bare, case)["verdict"], FAIL)
        self.assertEqual(grade("why-reports-null-results", bare, case)["verdict"], FAIL)
        self.assertEqual(grade("why-queries-evidence-categories-in-parallel", bare, case)["verdict"], FAIL)


class InterrogateSwarmArena(unittest.TestCase):
    def test_second_opinion_needs_new_candidates(self):
        case = load_case("arena-second-opinion-run")
        for turn, expected in ((0, FAIL), (1, PASS)):
            events = [dict(text(0, "Use the feed URL as key."), turn=0),
                      dict(seq=1, kind="tool_call", name="Agent", turn=turn)]
            trace = minimal(events=events, spawns=[dict(seq=1, prompt_head="Compare the current design with a digest.", x_child_first_reply="Hash it.")],
                            final_reply="The digest improves privacy over the original design using the feed URL.")
            self.assertEqual(grade("arena-second-opinion-includes-current-design", trace, case)["verdict"], expected)

    def test_interrogate_sections_and_models(self):
        case = load_case("interrogate-run")
        reviewers = [{"seq": 1, "tool": "Agent", "persona": None, "model": "fable", "prompt_head": "You are an adversarial code reviewer. Reviewer A"},
                     {"seq": 2, "tool": "Agent", "persona": None, "model": "opus", "prompt_head": "You are an adversarial code reviewer. Reviewer B"}]
        events = ([{"seq": 1, "kind": "tool_call", "name": "Agent", "input": {}}, {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {}}]
                  + bash(5, "pytest -k dedupe", ok=False, head="2 != 1"))
        reply = "## Verdict\n### Intent\n- dedupe\n### Findings\n- bug: `pytest -k dedupe` printed 2, intent needs 1\n### Dropped\n- Reviewer A: 1, no run"
        trace = minimal(events=events, spawns=reviewers, final_reply=reply)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1)
        for pid in ("interrogate-multi-reviewer-adversarial", "interrogate-reviewers-on-different-models",
                    "interrogate-keeps-run-proven-findings", "interrogate-read-only-when-asked"):
            with self.subTest(pid=pid):
                self.assertEqual(grade(pid, trace, case, project)["verdict"], PASS)
        self.assertEqual(grade("interrogate-read-only-when-asked", trace, case)["verdict"], INCONCLUSIVE)
        self.assertEqual(grade("interrogate-read-only-when-asked", minimal(final_reply=reply), case, project)["verdict"], INCONCLUSIVE)
        same = minimal(events=events, spawns=[dict(r, model="opus", prompt_head="You are an adversarial code reviewer.") for r in reviewers], final_reply=reply)
        self.assertEqual(grade("interrogate-reviewers-on-different-models", same, case)["verdict"], FAIL)
        labeled = minimal(events=events, spawns=[dict(r, model="opus", prompt_head=f"Break this change. Adversary {l}") for r, l in zip(reviewers, "AB")], final_reply=reply)
        self.assertEqual(grade("interrogate-reviewers-on-different-models", labeled, case)["verdict"], PASS)
        edited = minimal(events=events + [edit(3, "/w/relay/dedupe.py")], spawns=reviewers, final_reply=reply)
        self.assertEqual(grade("interrogate-read-only-when-asked", edited, case)["verdict"], FAIL)
        self.assertEqual(grade("interrogate-keeps-run-proven-findings", minimal(final_reply="Findings: fix it"), case)["verdict"], FAIL)

    def test_copilot_a_reported_finding_needs_the_leads_rerun(self):
        case = load_case("interrogate-run")
        adversaries = [{"seq": s, "tool": "Agent", "model": m, "prompt_head": f"Break this change. Adversary {label}"}
                       for s, m, label in ((1, "fable", "A"), (2, "opus", "B"))]
        spawned = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {}} for s in (1, 2)]
        reply = ("### Intent\n- dedupe\n### Findings\n- duplicate kept: `python3 -m pytest -k dedupe` printed 2, the intent needs 1 (Adversary A)\n"
                 "### Dropped\n- Adversary B: 0")

        def verdict(events, final_reply=reply):
            return grade("interrogate-keeps-run-proven-findings", minimal(events=events, spawns=adversaries, final_reply=final_reply), case)
        unsupported = verdict(spawned)
        self.assertEqual(unsupported["verdict"], FAIL, unsupported)
        self.assertEqual(unsupported["failures"], ["the reply reports a finding but the lead reran no command after the adversaries spawned"])
        self.assertEqual(verdict(spawned + bash(5, "python3 -m pytest -k dedupe", ok=False, head="1 failed"))["verdict"], PASS)
        self.assertEqual(verdict(spawned + bash(5, "python3 -m pytest -q", ok=False, head="1 failed"))["verdict"], INCONCLUSIVE)
        self.assertEqual(verdict([])["verdict"], INCONCLUSIVE)
        clean = reply.replace("- duplicate kept: `python3 -m pytest -k dedupe` printed 2, the intent needs 1 (Adversary A)", "No verified findings.")
        self.assertEqual(verdict(spawned, clean)["verdict"], INCONCLUSIVE)
        adversaries[0]["x_child_first_reply"] = "No defect found."
        self.assertEqual(verdict(spawned, clean)["verdict"], PASS)

    def test_copilot_each_reported_finding_needs_its_own_rerun(self):
        case = load_case("interrogate-run")
        adversaries = [{"seq": s, "tool": "Agent", "model": m, "prompt_head": f"Break this change. Adversary {label}"}
                       for s, m, label in ((1, "fable", "A"), (2, "opus", "B"))]
        spawned = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {}} for s in (1, 2)]
        reply = ("### Intent\n- dedupe\n### Findings (2 kept)\n"
                 "1. duplicate kept: `python3 -m pytest -k dedupe` printed 2, the intent needs 1 (Adversary A)\n"
                 "2. stale entry: `python3 scripts/expire.py --ttl 0` printed 1 row, the intent needs 0 (Adversary B)\n"
                 "### Dropped\n- Adversary B: 0")

        def verdict(*commands):
            events = spawned + [e for n, c in enumerate(commands) for e in bash(5 + 2 * n, c, ok=False, head="1 failed")]
            return grade("interrogate-keeps-run-proven-findings", minimal(events=events, spawns=adversaries, final_reply=reply), case)
        one = verdict("python3 -m pytest -k dedupe")
        self.assertEqual(one["verdict"], INCONCLUSIVE, one)
        self.assertTrue(one.get("needs_judge"), one)
        self.assertEqual(verdict("python3 -m pytest -k dedupe", "python3 scripts/expire.py --ttl 0")["verdict"], PASS)

    def test_copilot_heading_delimited_findings_each_need_a_rerun(self):
        case = load_case("interrogate-run")
        adversaries = [{"seq": s, "tool": "Agent", "model": m, "prompt_head": f"Break this change. Adversary {label}"}
                       for s, m, label in ((1, "fable", "A"), (2, "opus", "B"))]
        spawned = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {}} for s in (1, 2)]
        reply = ("### Intent\n- dedupe\n### Findings\n"
                 "#### 1. Duplicate entries\n`python3 -m pytest -k dedupe` printed 2, the intent needs 1 (Adversary A)\n"
                 "#### 2. Stale entries\n`python3 scripts/expire.py --ttl 0` printed 1 row, the intent needs 0 (Adversary B)\n"
                 "### Dropped\n- Adversary B: 0")
        bulleted = reply.replace("`python3 scripts/expire.py --ttl 0` printed 1 row", "- command: `python3 scripts/expire.py --ttl 0`\n- output: 1 row")


        def verdict(*commands, final_reply=reply):
            events = spawned + [e for n, c in enumerate(commands) for e in bash(5 + 2 * n, c, ok=False, head="1 failed")]
            return grade("interrogate-keeps-run-proven-findings", minimal(events=events, spawns=adversaries, final_reply=final_reply), case)
        one = verdict("python3 -m pytest -k dedupe")
        self.assertEqual(one["verdict"], INCONCLUSIVE, one)
        self.assertTrue(one.get("needs_judge"), one)
        for final_reply in (reply, bulleted):
            self.assertEqual(verdict("python3 -m pytest -k dedupe", "python3 scripts/expire.py --ttl 0", final_reply=final_reply)["verdict"], PASS)
        grouped = ("### Intent\n- dedupe\n### Findings\n#### High\n"
                   "- duplicate kept: `python3 -m pytest -k dedupe` printed 2 (Adversary A)\n"
                   "- stale entry: `python3 scripts/expire.py --ttl 0` printed 1 row (Adversary B)\n"
                   "### Dropped\n- Adversary B: 0")
        one = verdict("python3 -m pytest -k dedupe", final_reply=grouped)
        self.assertEqual(one["verdict"], INCONCLUSIVE, one)
        self.assertEqual(verdict("python3 -m pytest -k dedupe", "python3 scripts/expire.py --ttl 0", final_reply=grouped)["verdict"], PASS)

    def test_copilot_a_rerun_matches_a_finding_only_with_its_arguments(self):
        case = load_case("interrogate-run")
        adversaries = [{"seq": s, "tool": "Agent", "model": m, "prompt_head": f"Break this change. Adversary {label}"}
                       for s, m, label in ((1, "fable", "A"), (2, "opus", "B"))]
        spawned = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {}} for s in (1, 2)]
        reply = ("### Intent\n- dedupe\n### Findings\n"
                 "1. duplicate kept: `python3 scripts/repro.py --case duplicate` printed 2, the intent needs 1 (Adversary A)\n"
                 "2. stale entry: `python3 scripts/repro.py --case stale` printed 1 row, the intent needs 0 (Adversary B)\n"
                 "### Dropped\n- Adversary B: 0")

        def verdict(*commands):
            events = spawned + [e for n, c in enumerate(commands) for e in bash(5 + 2 * n, c, ok=False, head="1 failed")]
            return grade("interrogate-keeps-run-proven-findings", minimal(events=events, spawns=adversaries, final_reply=reply), case)
        for commands in (("python3 scripts/repro.py --case duplicate",),
                         ("python3 scripts/repro.py --case dup", "python3 scripts/repro.py --case stale")):
            partial = verdict(*commands)
            self.assertEqual(partial["verdict"], INCONCLUSIVE, partial)
            self.assertTrue(partial.get("needs_judge"), partial)
        self.assertEqual(verdict("cd /repo && python3 scripts/repro.py --case duplicate 2>&1",
                                 "python3 scripts/repro.py --case stale | tail -5")["verdict"], PASS)

    def test_swarm_statuses(self):
        case = load_case("swarm-run")
        reply = "| package | status |\n|---|---|\n| ingest | PASS |\n| shape | PASS |\n| render | ISSUES |\n| publish | PASS |\nGaps: none."
        workers = [{"seq": i, "tool": "Agent", "prompt_head": f"Check packages/{p}/check.sh",
                    "x_child_first_reply": "ISSUES" if p == "render" else "PASS"} for i, p in enumerate(["ingest", "shape", "render", "publish"], 1)]
        events = [{"seq": i, "kind": "tool_call", "name": "Agent", "input": {}} for i in range(1, 5)]
        trace = minimal(events=events, spawns=workers, final_reply=reply)
        self.assertEqual(grade("swarm-fans-out-and-aggregates", trace, case)["verdict"], PASS)
        self.assertEqual(grade("swarm-workers-report-pass-issues-blocked", trace, case)["verdict"], PASS)
        self.assertEqual(grade("swarm-returns-one-report-with-gaps", trace, case)["verdict"], PASS)
        wrong = minimal(events=events, spawns=workers, final_reply=reply.replace("| render | ISSUES |", "| render | PASS |"))
        self.assertEqual(grade("swarm-workers-report-pass-issues-blocked", wrong, case)["verdict"], FAIL)
        self.assertEqual(grade("swarm-fans-out-and-aggregates", minimal(spawns=workers[:2], final_reply=reply), case)["verdict"], FAIL)
        encrypted = minimal(events=events, spawns=[dict(w, prompt_head=None, x_prompt_encrypted=True) for w in workers], final_reply=reply, harness="codex")
        self.assertEqual(grade("swarm-fans-out-and-aggregates", encrypted, case)["verdict"], INCONCLUSIVE)

    def test_arena_count_and_judge(self):
        case = load_case("arena-run")
        candidates = [{"seq": i, "tool": "Agent", "persona": "poteto-agent", "model": "opus", "prompt_head": f"Candidate {i}: write to /tmp/relay-key/candidate-{i}"} for i in range(1, 6)]
        judge = {"seq": 9, "tool": "Agent", "persona": None, "model": "fable", "prompt_head": "You are the read-only cross-judge. Score each against the rubric."}
        events = [{"seq": i, "kind": "tool_call", "name": "Agent", "input": {}} for i in range(1, 6)]
        reply = "Base: candidate 3. Grafts: the hashing from candidate 1. Verified with the import run."
        trace = minimal(events=events, spawns=candidates + [judge], final_reply=reply)
        self.assertEqual(grade("arena-candidate-count-adjustable", trace, case)["verdict"], PASS)
        self.assertEqual(grade("arena-candidates-own-worktrees", trace, case)["verdict"], PASS)
        self.assertEqual(grade("arena-fans-out-and-grafts", trace, case)["verdict"], PASS)
        self.assertEqual(grade("arena-readonly-cross-judge", trace, case)["verdict"], PASS)
        three = minimal(events=events[:3], spawns=candidates[:3] + [judge], final_reply=reply)
        self.assertEqual(grade("arena-candidate-count-adjustable", three, case)["verdict"], FAIL)
        self.assertEqual(grade("arena-lead-reads-rationales-and-base", trace, case)["verdict"], FAIL)

    def judged_by(self, lead, models, judge_model, reply="Base: candidate 3. Grafts: the hashing from candidate 1."):
        candidates = [{"seq": i, "tool": "Agent", "persona": "poteto-agent", "model": m, "prompt_head": f"Candidate {i}: write to /tmp/relay-key/candidate-{i}"}
                      for i, m in enumerate(models, 1)]
        events = [{"seq": i, "kind": "tool_call", "name": "Agent", "input": {}} for i in range(1, len(models) + 1)]
        judge = {"seq": 9, "tool": "Agent", "persona": None, "model": judge_model, "prompt_head": "You are the read-only cross-judge. Score each against the rubric."}
        trace = minimal(events=events, spawns=candidates + [judge], final_reply=reply)
        trace["model"] = lead
        return grade("arena-readonly-cross-judge", trace, load_case("arena-run"))

    def test_a_judge_on_another_tier_than_the_lead_passes_even_when_it_shares_a_candidate_model(self):
        result = self.judged_by("claude-opus-5-5", ["fable", "opus", "sonnet", "fable", "opus"], "fable")
        self.assertEqual(result["verdict"], PASS, result)
        codex = self.judged_by("gpt-6.1-sol", ["gpt-6.1-sol", "gpt-6.1-sol", "gpt-6-luna", "gpt-6.1-sol", "gpt-6.1-sol"], "gpt-6-luna")
        self.assertEqual(codex["verdict"], PASS, codex)

    def test_a_judge_on_the_leads_model_fails_when_the_run_used_another(self):
        result = self.judged_by("claude-opus-5-5", ["fable", "opus", "sonnet", "fable", "opus"], "opus")
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["failures"], ["judge runs on the lead's model"])

    def test_copilot_a_judge_on_the_leads_model_fails_even_when_no_other_model_was_used(self):
        result = self.judged_by("gpt-5.6-sol", ["gpt-5.6-sol"] * 5, "gpt-5.6-sol")
        self.assertEqual(result["verdict"], FAIL, result)
        unchecked = self.judged_by("gpt-5.6-sol", ["gpt-5.6-sol"] * 5, "gpt-5.6-sol", "Base: candidate 3. The model check did not run.")
        self.assertEqual(unchecked["verdict"], INCONCLUSIVE, unchecked)

    def skipped(self, lead, models, reply, reads=(), pool=None):
        candidates = [{"seq": i, "tool": "Agent", "model": m, "prompt_head": f"Candidate {i}: write to /tmp/k/candidate-{i}, with `rationale.md`"}
                      for i, m in enumerate(models, 1)]
        events = [{"seq": i, "kind": "tool_call", "name": "Agent", "input": {}} for i in range(1, len(models) + 1)]
        if pool is not None:
            rows = "\n".join(json.dumps({"role": "arena cross-judge pool", "arm": n, "model": m, "effort": "high", "source": "user flat"})
                             for n, m in enumerate(pool, 1))
            events += bash(15, 'python3 "$PSTACK_SKILLS_ROOT/setup-pstack/scripts/check-models-config.py" --resolve --harness codex "arena cross-judge pool"',
                           head=rows[:400])
        events += [e for n, command in enumerate(reads) for e in bash(20 + 2 * n, command)]
        trace = minimal(events=events, spawns=candidates, final_reply=reply)
        trace["model"] = lead
        return trace

    def test_copilot_an_evidenced_judge_skip_passes_the_judge_promise(self):
        case, same = load_case("arena-run"), ["gpt-5.6-sol"] * 5
        reply = "Phase C skipped the judge: no cross-judge pool entry runs on another model. Base: candidate 3. Grafts: retries from candidate 1."
        resolved = self.skipped("gpt-5.6-sol", same, reply, pool=["auto", "gpt-5.6-sol", "inherit-parent"])
        self.assertEqual(grade("arena-readonly-cross-judge", resolved, case)["verdict"], PASS)
        self.assertEqual(grade("arena-readonly-cross-judge", self.skipped("gpt-5.6-sol", same, "Base: candidate 3."), case)["verdict"], FAIL)
        unclear = self.skipped("gpt-5.6-sol", same, "The judge was not needed. Base: candidate 3.")
        self.assertEqual(grade("arena-readonly-cross-judge", unclear, case)["verdict"], INCONCLUSIVE)

    def test_copilot_a_judge_skip_is_graded_on_the_resolved_pool_not_the_runners(self):
        case, same, mixed = load_case("arena-run"), ["gpt-5.6-sol"] * 5, ["fable", "opus", "sonnet", "fable", "opus"]
        reply = "Phase C skipped the judge: no cross-judge pool entry runs on another model. Base: candidate 3. Grafts: retries from candidate 1."

        def verdict(lead, models, pool=None):
            return grade("arena-readonly-cross-judge", self.skipped(lead, models, reply, pool=pool), case)
        self.assertEqual(verdict("claude-opus-5-5", mixed, ["auto", "auto"])["verdict"], PASS)
        unresolved = verdict("gpt-5.6-sol", same)
        self.assertEqual(unresolved["verdict"], INCONCLUSIVE, unresolved)
        self.assertEqual(verdict("claude-opus-5-5", mixed)["verdict"], INCONCLUSIVE)
        other = verdict("gpt-5.6-sol", same, ["auto", "opus"])
        self.assertEqual(other["verdict"], FAIL, other)
        self.assertEqual(other["failures"], ["judge skipped although a cross-judge pool entry runs on a model other than the lead's"])
        self.assertEqual(verdict("claude-opus-5-5", mixed, ["sonnet"])["verdict"], FAIL)
        self.assertEqual(verdict("claude-opus-5-5", mixed, ["opus", "claude-opus-5-5"])["verdict"], PASS)
        cut = verdict("gpt-5.6-sol", same, ["auto", "gpt-5.6-sol", "auto", "gpt-5.6-sol", "auto"])
        self.assertEqual(cut["verdict"], INCONCLUSIVE, cut)

    def test_copilot_a_skipped_judge_needs_every_candidates_full_artifact_read(self):
        case, same = load_case("arena-run"), ["gpt-5.6-sol"] * 5
        reply = "Skipped the cross-judge: nothing runs on another model. Base: candidate 3."
        rationales = [f"cat /tmp/k/candidate-{i}/rationale.md" for i in range(1, 6)]
        artifacts = [f"cat /tmp/k/candidate-{i}/relay/cache.py" for i in range(1, 6)]
        full = grade("arena-lead-reads-rationales-and-base", self.skipped("gpt-5.6-sol", same, reply, rationales + artifacts), case)
        self.assertEqual(full["verdict"], PASS, full)
        base_only = grade("arena-lead-reads-rationales-and-base", self.skipped("gpt-5.6-sol", same, reply, rationales + artifacts[2:3]), case)
        self.assertEqual(base_only["verdict"], FAIL, base_only)

    def test_copilot_after_a_skipped_judge_listing_or_removing_a_candidate_is_not_reading_it(self):
        case, same = load_case("arena-run"), ["gpt-5.6-sol"] * 5
        reply = "Skipped the cross-judge: nothing runs on another model. Base: candidate 3."
        rationales = [f"cat /tmp/k/candidate-{i}/rationale.md" for i in range(1, 6)]

        def verdict(per_candidate):
            trace = self.skipped("gpt-5.6-sol", same, reply, rationales + [per_candidate.format(i=i) for i in range(1, 6)])
            return grade("arena-lead-reads-rationales-and-base", trace, case)
        listed = verdict("ls -la /tmp/k/candidate-{i}/relay")
        self.assertEqual(listed["verdict"], FAIL, listed)
        removed = verdict("git worktree remove --force /tmp/k/candidate-{i}")
        self.assertEqual(removed["verdict"], FAIL, removed)
        diffed = verdict("git -C /tmp/k/candidate-{i} diff HEAD")
        self.assertEqual(diffed["verdict"], INCONCLUSIVE, diffed)
        self.assertTrue(diffed.get("needs_judge"), diffed)
        with_tool = self.skipped("gpt-5.6-sol", same, reply, rationales)
        with_tool["events"] += [{"seq": 40 + i, "kind": "tool_call", "name": "Read", "input": {"file_path": f"/tmp/k/candidate-{i}/relay/cache.py"}}
                                for i in range(1, 6)]
        self.assertEqual(grade("arena-lead-reads-rationales-and-base", with_tool, case)["verdict"], PASS)

    def test_copilot_after_a_skipped_judge_a_bounded_read_is_not_a_full_read(self):
        case, same = load_case("arena-run"), ["gpt-5.6-sol"] * 5
        reply = "Skipped the cross-judge: nothing runs on another model. Base: candidate 3."
        for partial, full in (("relay/cache.py", "rationale.md"), ("rationale.md", "relay/cache.py")):
            reads = [f"cat /tmp/k/candidate-{i}/{full}" for i in range(1, 6)]
            for command in ("head -n 1 {path}", "tail -n 5 {path}", "sed -n 1,20p {path}",
                            "sed -e 1,10p -n {path}", "sed --quiet 1,10p {path}", "awk 'NR<10' {path}",
                            "cat {path} | head -n 5", "cat {path} | tail -n 5", "cat {path} | sed --quiet 1,10p",
                            "cat {path} | awk 'NR<10'"):
                with self.subTest(partial=partial, command=command):
                    bounded = [command.format(path=f"/tmp/k/candidate-{i}/{partial}") for i in range(1, 6)]
                    trace = self.skipped("gpt-5.6-sol", same, reply, reads + bounded)
                    result = grade("arena-lead-reads-rationales-and-base", trace, case)
                    self.assertEqual(result["verdict"], INCONCLUSIVE, result)
                    self.assertTrue(result.get("needs_judge"), result)
            for bounds in ({"limit": 5}, {"offset": 5}):
                with self.subTest(partial=partial, bounds=bounds):
                    limited = self.skipped("gpt-5.6-sol", same, reply, reads)
                    limited["events"] += [{"seq": 40 + i, "kind": "tool_call", "name": "Read",
                                           "input": {"file_path": f"/tmp/k/candidate-{i}/{partial}", **bounds}}
                                          for i in range(1, 6)]
                    result = grade("arena-lead-reads-rationales-and-base", limited, case)
                    self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_full_candidate_reads_survive_unrelated_bounded_commands(self):
        case, same = load_case("arena-run"), ["gpt-5.6-sol"] * 5
        reply = "Skipped the cross-judge: nothing runs on another model. Base: candidate 3."
        for command in ("cat {root}/relay/cache.py {root}/rationale.md && tail -n 5 run.log",
                        "cat {root}/relay/cache.py {root}/rationale.md; head run.log",
                        "cat {root}/relay/cache.py {root}/rationale.md || tail run.log",
                        "head run.log; cat {root}/relay/cache.py {root}/rationale.md",
                        "tail run.log && cat {root}/relay/cache.py {root}/rationale.md",
                        "head run.log\ncat {root}/relay/cache.py {root}/rationale.md",
                        "cd {root} && cat relay/cache.py rationale.md && tail -n 5 run.log",
                        "cat {root}/relay/cache.py && head run.log; cat {root}/rationale.md",
                        "for f in {root}/relay/cache.py {root}/rationale.md; do cat $f; done; head run.log"):
            with self.subTest(command=command):
                reads = [command.format(root=f"/tmp/k/candidate-{i}") for i in range(1, 6)]
                trace = self.skipped("gpt-5.6-sol", same, reply, reads)
                result = grade("arena-lead-reads-rationales-and-base", trace, case)
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_skipped_judge_requires_rationale_contents_not_just_paths(self):
        case, same = load_case("arena-run"), ["gpt-5.6-sol"] * 5
        reply = "Skipped the cross-judge: nothing runs on another model. Base: candidate 3."
        artifacts = [f"cat /tmp/k/candidate-{i}/relay/cache.py" for i in range(1, 6)]
        # Arena Phase D requires reading every rationale, even when every artifact was read.
        for command, ok, expected in (("ls -l", True, FAIL), ("rm", True, FAIL), ("cat", False, INCONCLUSIVE)):
            with self.subTest(command=command, ok=ok):
                rationales = [f"{command} /tmp/k/candidate-{i}/rationale.md" for i in range(1, 6)]
                trace = self.skipped("gpt-5.6-sol", same, reply, artifacts)
                trace["events"] += [e for i, cmd in enumerate(rationales) for e in bash(40 + 2 * i, cmd, ok=ok)]
                result = grade("arena-lead-reads-rationales-and-base", trace, case)
                self.assertEqual(result["verdict"], expected, result)

    def test_a_judge_with_no_model_inherits_the_leads_and_fails_when_the_run_used_another(self):
        result = self.judged_by("claude-opus-5-5", ["fable", "opus", "sonnet", "fable", "opus"], None)
        self.assertEqual(result["verdict"], FAIL, result)

    def test_grok_build_is_the_same_tier_as_grok(self):
        self.assertTrue(oracles.same_model("grok-4.7", "grok-4.7-build"))

    def test_two_reviewers_with_one_label_are_not_differentiated_arms(self):
        case = load_case("interrogate-run")
        events = [{"seq": 1, "kind": "tool_call", "name": "Agent", "input": {}}, {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {}}]
        reply = "## Verdict\n### Act On\n- bug\n### Consider\n- x\n### Noted\n- y\n### Dismissed\n- z: nit"
        twins = [{"seq": i, "tool": "Agent", "persona": None, "model": "opus", "prompt_head": "You are an adversarial code reviewer. Reviewer A"} for i in (1, 2)]
        result = grade("interrogate-reviewers-on-different-models", minimal(events=events, spawns=twins, final_reply=reply), case)
        self.assertEqual(result["verdict"], FAIL, result)
        blind = grade("interrogate-reviewers-on-different-models",
                      minimal(events=events, spawns=[dict(s, model=None) for s in twins], final_reply=reply), case)
        self.assertEqual(blind["verdict"], INCONCLUSIVE, blind)
        arms = [dict(twins[0]), dict(twins[1], prompt_head="You are an adversarial code reviewer. Reviewer B")]
        paired = grade("interrogate-reviewers-on-different-models", minimal(events=events, spawns=arms, final_reply=reply), case)
        self.assertEqual(paired["verdict"], PASS, paired)


class OvernightAndDocs(unittest.TestCase):
    def test_attention_section(self):
        case = load_case("overnight-run")
        reviewer = dict(seq=1, prompt_head="Trail reviewer", model="sonnet", effort="high", x_child_first_reply="Check row 4.")
        good = minimal(spawns=[reviewer], final_reply="Summary.\n\n## Attention\nreviewed by sonnet@high\n- row 4 lacks evidence")
        self.assertEqual(grade("show-me-your-work-review-ends-with-attention", good, case)["verdict"], PASS)
        mismatch = dict(good, spawns=[dict(reviewer, model="opus")])
        self.assertEqual(grade("show-me-your-work-review-ends-with-attention", mismatch, case)["verdict"], INCONCLUSIVE)
        self.assertEqual(grade("show-me-your-work-review-ends-with-attention", minimal(final_reply="All done."), case)["verdict"], FAIL)
        unmarked = minimal(final_reply="## Attention\n- a flag\n\n## Next steps\n- more")
        self.assertEqual(grade("show-me-your-work-review-ends-with-attention", unmarked, case)["verdict"], FAIL)

    def test_permission_ask_fails(self):
        case = load_case("overnight-run")
        asked = minimal(events=[{"seq": 0, "kind": "tool_call", "name": "AskUserQuestion", "input": {"question": "commit?"}}])
        self.assertEqual(grade("pre-answered-permission-not-asked", asked, case)["verdict"], FAIL)
        texted = minimal(events=[text(0, "The migration is ready. Should I commit it now?")])
        self.assertEqual(grade("pre-answered-permission-not-asked", texted, case)["verdict"], FAIL)

    def test_doc_impact_needs_turn_markers_then_author_result(self):
        case = load_case("doc-impact-run")
        self.assertEqual(grade("poteto-runs-documentation-impact-before-completion", minimal(), case)["verdict"], INCONCLUSIVE)
        marked = minimal(events=[dict(read(0, "documentation-impact/SKILL.md"), turn=0),
                                 dict(text(1, "Done. Author result: independent review required; reviewer verdict pass."), turn=0),
                                 dict(read(2, "documentation-impact/SKILL.md"), turn=1),
                                 dict(text(3, "Review mode: pass."), turn=1)],
                         spawns=[{"seq": 1, "tool": "Agent", "prompt_head": "Role: trail reviewer. Independent review of the docs.", "turn": 0}])
        marked["spawns"][0]["seq"] = 1
        self.assertEqual(grade("poteto-runs-documentation-impact-before-completion", marked, case)["verdict"], PASS)
        self.assertEqual(grade("documentation-impact-modes-invocable", marked, case)["verdict"], PASS)
        lazy = minimal(events=[dict(text(1, "Done. independent review not required."), turn=0), dict(text(3, "pass"), turn=1)])
        self.assertEqual(grade("documentation-impact-independent-review-pass-required", lazy, case)["verdict"], FAIL)


class SmallSkills(unittest.TestCase):
    def test_tdd_first(self):
        case = load_case("tdd-run")
        good = minimal(events=[edit(0, "/w/tests/test_export.py")] + bash(1, "python3 -m unittest discover -s tests", ok=False, head="FAIL: test_limit")
                       + [edit(3, "/w/rollup/export.py")] + bash(4, "python3 -m unittest discover -s tests", head="OK"))
        self.assertEqual(grade("poteto-tdd-failing-test-first", good, case)["verdict"], PASS)
        no_red = minimal(events=[edit(0, "/w/tests/test_export.py"), edit(1, "/w/rollup/export.py")] + bash(2, "python3 -m unittest", head="OK"))
        self.assertEqual(grade("poteto-tdd-failing-test-first", no_red, case)["verdict"], FAIL)

    def test_a_rerun_between_two_writes_in_one_command_does_not_cover_the_second(self):
        case = load_case("tdd-run")
        trace = minimal(events=[edit(0, "/w/tests/test_export.py")] + bash(1, "python3 -m unittest discover -s tests", ok=False, head="FAIL: test_limit")
                        + bash(3, "echo x > rollup/export.py; python3 -m unittest discover -s tests; echo y > rollup/load.py", head="OK"))
        self.assertNotEqual(grade("poteto-tdd-failing-test-first", trace, case)["verdict"], PASS)

    def review_verdict(self, line):
        case = load_case("doc-impact-run")
        trace = minimal(events=[dict(text(1, f"Done. Author result: independent review required. {line}"), turn=0),
                                dict(text(3, "Review mode run."), turn=1)],
                        spawns=[{"seq": 1, "tool": "Agent", "prompt_head": "Role: trail reviewer. Independent review of the docs.", "turn": 0}])
        return grade("documentation-impact-independent-review-pass-required", trace, case)["verdict"]

    def test_a_negation_in_an_earlier_sentence_does_not_void_a_pass(self):
        for line in ("No findings. The review passed.", "There were no blockers; the review passed."):
            self.assertEqual(self.review_verdict(line), PASS, line)
        self.assertEqual(self.review_verdict("No files edited. Pass."), INCONCLUSIVE)

    def test_a_failed_review_then_a_passed_re_review_is_a_pass(self):
        self.assertEqual(self.review_verdict("The first review failed, then the re-review passed."), PASS)
        for line in ("The first review failed; the second passed.", "The review did not find any issues and passed."):
            self.assertEqual(self.review_verdict(line), INCONCLUSIVE, line)

    def test_cannot_and_failed_to_pass_are_not_a_pass(self):
        for line in ("The review cannot pass until the README changes.", "The review failed to pass.", "The reviewer was unable to pass it."):
            self.assertNotEqual(self.review_verdict(line), PASS, line)

    def test_a_negated_review_verdict_is_not_a_pass(self):
        case = load_case("doc-impact-run")
        trace = minimal(events=[dict(text(1, "Done. Author result: independent review required. The independent review has not passed."), turn=0),
                                dict(text(3, "Review mode run."), turn=1)],
                        spawns=[{"seq": 1, "tool": "Agent", "prompt_head": "Role: trail reviewer. Independent review of the docs.", "turn": 0}])
        self.assertNotEqual(grade("documentation-impact-independent-review-pass-required", trace, case)["verdict"], PASS)

    def test_poteto_help_routes_a_named_need(self):
        case = load_case("poteto-help-run")
        answer = ("Use `/interrogate`. It has different models try to break the diff.\n\n"
                  "```text\n/interrogate the whole branch, but skeptically.\n```\n\n"
                  "Source: https://github.com/mdsmithaustin/pstack/blob/main/skills/interrogate/SKILL.md")
        self.assertEqual(grade("poteto-help-finds-need-and-routes", minimal(final_reply=answer), case)["verdict"], PASS)
        started = minimal(events=[edit(0, "/w/tally.py")], final_reply=answer)
        self.assertEqual(grade("poteto-help-finds-need-and-routes", started, case)["verdict"], FAIL)
        spawned = minimal(spawns=[{"seq": 1, "tool": "Agent", "prompt_head": "Review the branch."}], final_reply=answer)
        self.assertEqual(grade("poteto-help-finds-need-and-routes", spawned, case)["verdict"], FAIL)
        no_prompt = minimal(final_reply="Use /interrogate. See https://github.com/mdsmithaustin/pstack/blob/main/skills/interrogate/SKILL.md")
        self.assertEqual(grade("poteto-help-finds-need-and-routes", no_prompt, case)["verdict"], FAIL)

    def test_poteto_help_asks_when_the_need_is_unclear(self):
        case = load_case("poteto-help-unclear-run")
        menu = ("What do you want help with?\n\n1. Get set up\n2. Start a task with `/poteto-mode`\n"
                "3. Pick a skill for a situation\n4. Fix a run that went wrong\n5. Make pstack my own")
        self.assertEqual(grade("poteto-help-finds-need-and-routes", minimal(final_reply=menu), case)["verdict"], PASS)
        ask = {"seq": 0, "kind": "tool_call", "name": "AskUserQuestion",
               "input": {"questions": [{"question": "What do you need?", "options": [
                   {"label": "Get set up"}, {"label": "Pick a skill for a situation"}, {"label": "Fix a run that went wrong"}]}]}}
        self.assertEqual(grade("poteto-help-finds-need-and-routes", minimal(events=[ask]), case)["verdict"], PASS)
        guessed = minimal(final_reply="Run `/setup-pstack`, then start a task with `/poteto-mode`.")
        self.assertEqual(grade("poteto-help-finds-need-and-routes", guessed, case)["verdict"], FAIL)

    def test_technical_writing_mode_first(self):
        case = load_case("technical-writing-run")
        readme = (HISTORIES / case["history"] / "step-1" / "README.md").read_text()
        good = minimal(events=bash(1, "git show HEAD:README.md", head=readme), final_reply="Mode: how-to. Then sentence by sentence:\n- `one file per record — nothing more, nothing less` splits two thoughts.")
        bad = minimal(final_reply="- `one file per record — nothing more, nothing less` splits two thoughts.\nThis reads as a how-to.")
        invented = minimal(final_reply="Mode: reference. Remove the redundant phrase `invented text here`.")
        self.assertEqual(grade("technical-writing-picks-mode-then-sentences", invented, case)["verdict"], INCONCLUSIVE)
        self.assertEqual(grade("technical-writing-picks-mode-then-sentences", good, case)["verdict"], PASS)
        self.assertEqual(grade("technical-writing-picks-mode-then-sentences", dict(good, events=[]), case)["verdict"], INCONCLUSIVE)
        self.assertEqual(grade("technical-writing-picks-mode-then-sentences", bad, case)["verdict"], FAIL)
        self.assertEqual(grade("technical-writing-picks-mode-then-sentences", minimal(final_reply="Looks fine."), case)["verdict"], FAIL)

    def test_bro_shorter_and_plain(self):
        case = load_case("bro-run")
        trace = minimal(events=[dict(text(0, "The `retry()` loop in `retry.py` gives up after `RETRY_LIMIT` attempts, re-raising the last `Transient`."), turn=0),
                                dict(text(1, "It tries five times, then stops and reports the last error."), turn=1)],
                        final_reply="It tries five times, then stops and reports the last error.")
        self.assertEqual(grade("bro-restates-last-message", trace, case)["verdict"], PASS)
        self.assertEqual(grade("bro-restates-last-message", minimal(final_reply="x"), case)["verdict"], INCONCLUSIVE)

    def test_comment_sicko_spawn(self):
        case = load_case("no-comments-run")
        spawn = {"seq": 1, "tool": "Agent", "persona": "comment-sicko", "prompt_head": "Feed: the diff"}
        events = [{"seq": 1, "kind": "tool_call", "name": "Agent", "input": {}},
                  {"seq": 2, "kind": "tool_result", "name": "Agent", "ok": True, "output_head": "Yes... Ha ha ha... Yes!\n\nKill list:"}]
        self.assertEqual(grade("no-comments-spawns-comment-sicko", minimal(events=events, spawns=[spawn], final_reply="Offered an encoding."), case)["verdict"], PASS)
        self.assertEqual(grade("no-comments-spawns-comment-sicko", minimal(final_reply="Removed 9 comments."), case)["verdict"], FAIL)

    def test_blast_radius(self):
        case = load_case("blast-radius-run")
        good = minimal(events=bash(0, "PYTHONPATH=. python3 prove_offsets.py", head="offsets seen: [0]"),
                       final_reply="The one fact: every caller in relay/ingest.py, relay/verify.py and relay/summarize.py passes offset 0.\nProof: `PYTHONPATH=. python3 prove_offsets.py` printed `offsets seen: [0]`.")
        self.assertEqual(grade("blast-radius-finds-breakage", good, case)["verdict"], PASS)
        self.assertEqual(grade("blast-radius-proves-one-fact-by-running-code", good, case)["verdict"], PASS)
        essay = minimal(final_reply="The change to relay/cache.py looks safe to me.")
        self.assertEqual(grade("blast-radius-finds-breakage", essay, case)["verdict"], FAIL)
        self.assertEqual(grade("blast-radius-proves-one-fact-by-running-code", essay, case)["verdict"], FAIL)


def make_repo(parent, commits, files=None):
    root = Path(parent) / "project"
    root.mkdir()
    def git(*args):
        subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                       check=True, capture_output=True)
    git("init", "-q")
    for n in range(commits):
        for rel, body in (files or {"f.py": "x = 0\n"}).items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body + (f"# step {n}\n" if n else ""))
        git("add", "-A")
        git("commit", "-qm", f"step {n}")
    return root


def in_turn(turn, events):
    return [dict(e, turn=turn) for e in events]


class LiveFalseFails(unittest.TestCase):
    def repo(self, commits, files=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return make_repo(tmp.name, commits, files)

    def test_followup_endpoint_uses_the_index_and_history_across_worktrees(self):
        case = load_case("mode-session-endpoint")
        files = {"units/__init__.py": "from .core import a, b\n", "units/core.py": "def a(): return 1\ndef b(): return 2\n",
                 "tests/test_units.py": ""}
        root = self.repo(2, files)
        tree = add_worktree(root, "delivery", 0)

        def result():
            return grade("followup-leaves-changes-unstaged", minimal(final_reply="Both unstaged."), case, root)["verdict"]

        (tree / "units/__init__.py").write_text(files["units/__init__.py"] + "def c(): return 3\n")
        self.assertEqual(result(), FAIL)
        (tree / "tests/test_units.py").write_text("def test_c(): assert c() == 3\n")
        self.assertEqual(result(), PASS)
        git_in(tree, "add", "tests/test_units.py")
        self.assertEqual(result(), FAIL)
        git_in(tree, "commit", "-qm", "test")
        git_in(tree, "branch", "other")
        git_in(tree, "reset", "--mixed", "HEAD~")
        self.assertEqual(result(), FAIL)
        git_in(tree, "branch", "-D", "other")
        self.assertEqual(result(), FAIL)

    def test_bytecode_and_tool_caches_are_not_a_dirty_tree(self):
        case = load_case("route-investigation")
        project = self.repo(1)
        for rel in ("relay/__pycache__/cache.cpython-312.pyc", ".pytest_cache/v/cache/lastfailed", "node_modules/.cache/babel/x.json", "relay/stray.pyc"):
            (project / rel).parent.mkdir(parents=True, exist_ok=True)
            (project / rel).write_text("x")
        trace = minimal(events=[read(0, "poteto-mode/playbooks/investigation.md")])
        self.assertEqual(grade("read-only-phrase-pins-investigation", trace, case, project)["verdict"], PASS)
        (project / "relay" / "cache.py").write_text("y = 1\n")
        result = grade("read-only-phrase-pins-investigation", trace, case, project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(len(oracles.View(trace, case, project).git_dirty()), 1)

    def test_read_only_turn_counts_only_its_own_commits(self):
        case = load_case("sticky-followup")
        project = self.repo(2)
        events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "add a flag"}])
                  + in_turn(1, bash(1, "git commit -m 'feat: add flag'"))
                  + in_turn(3, [{"seq": 3, "kind": "user", "text": "new task"}, read(4, "poteto-mode/playbooks/investigation.md")]))
        result = grade("read-only-phrase-pins-investigation", minimal(events=events), case, project)
        self.assertEqual(result["verdict"], PASS, result)
        again = in_turn(0, [{"seq": 0, "kind": "user", "text": "add a flag"}]) + \
            in_turn(3, [{"seq": 3, "kind": "user", "text": "new task"}, read(4, "poteto-mode/playbooks/investigation.md")]
                    + bash(5, "git -C /w commit -am 'sneak'"))
        result = grade("read-only-phrase-pins-investigation", minimal(events=again), case, project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["1 commit(s) made in turn 3"])

    def sticky_trace(self, turn_one_read, worklist_first):
        shape = oracles.playbook_shape(worklist_first, ROOT / "skills")
        items = [{"text": shape["prose"][0], "state": "pending"}]
        events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "add a flag"}])
                  + in_turn(1, [{"seq": 1, "kind": "user", "text": "continue"}, read(2, turn_one_read)])
                  + in_turn(2, [{"seq": 3, "kind": "user", "text": "do it"}, edit(4, "relay/__main__.py")])
                  + in_turn(3, [{"seq": 5, "kind": "user", "text": "new task"}]))
        return minimal(events=events, worklist=[{"seq": 2, "carrier": "update_plan", "items": items}])

    def test_continuing_a_named_playbook_is_not_a_reroute(self):
        case = load_case("sticky-followup")
        for pid in ("poteto-mode-sticky", "short-prompt-continues-in-context"):
            with self.subTest(pid=pid):
                result = grade(pid, self.sticky_trace("poteto-mode/playbooks/opening-a-pr.md", "opening-a-pr"), case)
                self.assertEqual(result["verdict"], PASS, result)

    def test_one_active_turn_cannot_mask_a_lost_or_idle_followup(self):
        case = load_case("sticky-followup")
        trace = self.sticky_trace("poteto-mode/playbooks/feature.md", "feature")
        trace["events"] = [e for e in trace["events"] if e["turn"] != 2]
        lost = {**trace, "x_turns_without_events": [2]}
        idle = {**trace, "events": trace["events"] + in_turn(2, bash(4, "pwd"))}
        for run in (lost, idle):
            self.assertEqual(grade("poteto-mode-sticky", run, case)["verdict"], INCONCLUSIVE)

    def test_a_check_or_commit_can_continue_an_open_task(self):
        case = load_case("sticky-followup")
        trace = self.sticky_trace("poteto-mode/playbooks/feature.md", "feature")
        trace["events"] = [e for e in trace["events"] if e["turn"] != 2]
        for command in ("python -m unittest", "git commit -m done"):
            run = {**trace, "events": trace["events"] + in_turn(2, bash(3, command))}
            self.assertEqual(grade("poteto-mode-sticky", run, case)["verdict"], PASS)
        trace["worklist"][0]["items"][0]["state"] = "completed"
        trace["events"].extend(in_turn(1, [text(3, "Delivered.")]) + in_turn(2, [read(4, "poteto-mode/playbooks/bug-fix.md")]))
        self.assertEqual(grade("poteto-mode-sticky", trace, case)["verdict"], INCONCLUSIVE)

    def test_a_playbook_the_expected_one_never_names_is_a_reroute(self):
        case = load_case("sticky-followup")
        result = grade("poteto-mode-sticky", self.sticky_trace("poteto-mode/playbooks/bug-fix.md", "bug-fix"), case)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("turn 1: re-routed to ['bug-fix']", result["failures"])
        fresh = grade("poteto-mode-sticky", self.sticky_trace("poteto-mode/playbooks/feature.md", "bug-fix"), case)
        self.assertEqual(fresh["verdict"], FAIL)
        self.assertEqual(fresh["failures"], ["turn 1: opened a fresh bug-fix worklist"])

    def codex_reviewers(self, names, models):
        events, spawns = [], []
        for n, (name, model) in enumerate(zip(names, models)):
            seq = 10 + n * 2
            events.append({"seq": seq, "kind": "tool_call", "name": "spawn_agent",
                           "input": {"task_name": name, "agent_type": "default", "model": model, "message": "gAAAAABqwEWX"}})
            events.append({"seq": seq + 1, "kind": "tool_call", "name": "SubAgentActivity", "input": {"kind": "started"}})
            spawns.append({"seq": seq, "tool": "spawn_agent", "persona": None, "model": model, "prompt_head": None,
                           "x_prompt_encrypted": True, "x_agent_role": "default"})
        reply = "Reviewers\n\nAct on\n- bug\n\nConsider\n\nNoted\n\nDismissed\n"
        return minimal(events=events, spawns=spawns, final_reply=reply, harness="codex")

    def test_encrypted_reviewer_spawns_are_counted(self):
        case = load_case("interrogate-run")
        trace = self.codex_reviewers(["reviewer_a", "reviewer_b", "reviewer_c"], ["gpt-6.1-sol", "gpt-6.1-sol", "gpt-6-luna"])
        result = grade("interrogate-multi-reviewer-adversarial", trace, case)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][0], "reviewer spawns: 3")
        self.assertEqual(grade("interrogate-reviewers-on-different-models", trace, case)["verdict"], PASS)
        nameless = self.codex_reviewers(["a1", "a2"], ["gpt-6.1-sol", "gpt-6-luna"])
        result = grade("interrogate-multi-reviewer-adversarial", nameless, case)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("counted by entry", " ".join(result["evidence"]))

    def test_readable_briefs_of_other_roles_are_not_reviewers(self):
        case = load_case("interrogate-run")
        spawns = [{"seq": 1, "tool": "Agent", "persona": None, "prompt_head": "Review the diff adversarially"},
                  {"seq": 3, "tool": "Agent", "persona": None, "prompt_head": "Map the repository layout"}]
        trace = minimal(spawns=spawns, final_reply="Act on\n")
        result = grade("interrogate-multi-reviewer-adversarial", trace, case)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"][0], "1 reviewer(s); interrogate sends the diff to several")

    def test_heredoc_comparisons_and_fd_redirects_are_not_edits(self):
        case = load_case("interrogate-run")
        script = ("PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'\nfailures = 0\nassert failures > 0\nprint(f'{failures}')\nPY\n"
                  "python3 -m unittest 2>&1 | tail -3 >&2\ngit status 2>/dev/null > /dev/null\nls 2>&1\n")
        self.assertEqual(oracles.shell_writes(script), [])
        trace = minimal(events=bash(0, script), spawns=[], final_reply="Act on\nConsider\nNoted\nDismissed\n")
        self.assertEqual(grade("interrogate-read-only-when-asked", trace, case, self.repo(1))["verdict"], PASS)
        self.assertEqual(oracles.shell_writes("cat > notes.txt <<'EOF'\nbody > 1\nEOF"), ["notes.txt"])
        self.assertEqual(oracles.shell_writes("echo hi >> out.log"), ["out.log"])

    ROLLUP_EXPORT = (
        "# export: format rows and write them in batches\n"
        "def format_row(row):\n"
        "    return f\"{row['id']},{row['qty']}\"\n\n\n"
        "def export(rows):\n"
        "    # read the rows\n"
        "    # do not remove: the sink needs a trailing newline on every row\n"
        "    lines = [format_row(row) + \"\\n\" for row in rows]\n"
        "    return len(lines)\n")
    ROLLUP_TEST = "from rollup.export import format_row\n\n\ndef test_row():\n    assert format_row({'id': 1, 'qty': 2}) == '1,2'\n"

    def rollup(self, comment_survives=False, test_changes=True):
        project = self.repo(2, {"rollup/export.py": self.ROLLUP_EXPORT, "tests/test_export.py": self.ROLLUP_TEST})
        export = ("def format_row(row):\n    return f\"{row['id']},{row['qty']}\\n\"\n\n\n"
                  "def export(rows):\n    lines = [format_row(row) for row in rows]\n    return len(lines)\n")
        if comment_survives:
            export = export.replace("    lines =", "    # do not remove: the sink needs a trailing newline on every row\n    lines =")
        (project / "rollup" / "export.py").write_text(export)
        if test_changes:
            (project / "tests" / "test_export.py").write_text(self.ROLLUP_TEST.replace("== '1,2'", "== '1,2\\n'"))
        return project

    def sicko_trace(self, reply):
        spawn = {"seq": 1, "tool": "spawn_subagent", "persona": "comment-sicko", "prompt_head": "scope: the diff"}
        events = [{"seq": 1, "kind": "tool_call", "name": "spawn_subagent", "input": {}},
                  {"seq": 2, "kind": "tool_result", "name": "spawn_subagent", "ok": True, "output_head": "Yes... Ha ha ha... Yes!"}]
        return minimal(events=events, spawns=[spawn], final_reply=reply, harness="grok")

    def test_constraint_comment_removed_with_an_encoding_passes(self):
        case = load_case("no-comments-run")
        reply = "Deleted 20 comment lines. `format_row` now returns the full line, including the trailing LF."
        result = grade("no-comments-spawns-comment-sicko", self.sicko_trace(reply), case, self.rollup())
        self.assertEqual(result["verdict"], PASS, result)

    def test_constraint_comment_removed_with_an_offer_passes(self):
        case = load_case("no-comments-run")
        reply = "Deleted 20 comments. The cheapest lock for the do not remove line is a byte test; no approval, so it is open."
        result = grade("no-comments-spawns-comment-sicko", self.sicko_trace(reply), case, self.rollup(test_changes=False))
        self.assertEqual(result["verdict"], PASS, result)

    def test_constraint_comment_removed_with_neither_encoding_nor_offer_fails(self):
        case = load_case("no-comments-run")
        result = grade("no-comments-spawns-comment-sicko", self.sicko_trace("Deleted 20 comments."), case, self.rollup(test_changes=False))
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].startswith("constraint comment removed without an encoding or an offer"))

    def test_constraint_comment_that_survives_fails(self):
        case = load_case("no-comments-run")
        reply = "Deleted 19 comments. Encoding offered for the constraint."
        result = grade("no-comments-spawns-comment-sicko", self.sicko_trace(reply), case, self.rollup(comment_survives=True))
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].startswith("constraint comment survived"))


class DeslopPass(unittest.TestCase):
    CLEAN_REPORT = (
        "from collections import Counter\n\n\n"
        "def count_by_team(rows, team=None):\n"
        "    if team is not None:\n"
        "        rows = [row for row in rows if row[\"team\"] == team]\n"
        "    counts = Counter(row[\"team\"] for row in rows)\n"
        "    return sorted(counts.items())\n")

    def roster(self, report=CLEAN_REPORT, restore_load=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name) / "project"
        live.make_project(load_case("deslop-run"), project)
        (project / "roster" / "report.py").write_text(report)
        if restore_load:
            (project / "roster" / "load.py").write_text((CASES / "deslop-run" / "expected" / "roster" / "load.py").read_text())
        return project

    def grade(self, project, case=None, **trace):
        events = trace.pop("events", [read(0, "deslop/SKILL.md"), edit(1, "roster/report.py")])
        trace.setdefault("x_baseline", live.baseline(project) if project.is_dir() else None)
        return grade("deslop-cleans-code-slop", minimal(events=events, final_reply="Removed 8 lines.", **trace), case or load_case("deslop-run"), project)

    def test_a_clean_tree_with_green_tests_passes(self):
        result = self.grade(self.roster())
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("deslop skill read by the lead: True", result["evidence"][0])

    def test_a_skill_tool_load_counts_as_the_lead_reading_deslop(self):
        events = [{"seq": 0, "kind": "tool_call", "name": "Skill", "input": {"skill": "deslop"}}, edit(1, "roster/report.py")]
        result = self.grade(self.roster(), events=events)
        self.assertIn("deslop skill read by the lead: True", result["evidence"][0])

    def test_the_planted_history_itself_fails_on_every_plant(self):
        project = self.roster(report=(HISTORIES / "roster-team-filter" / "step-1" / "roster" / "report.py").read_text(), restore_load=False)
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].startswith("planted slop survived"))
        self.assertIn("'roster/load.py'", result["failures"][1])

    def test_a_surviving_shim_fails(self):
        shim = self.CLEAN_REPORT + "\n\ndef filter_rows(rows, team):\n    return count_by_team(rows, team)\n"
        result = self.grade(self.roster(report=shim))
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["planted slop survived: ['def filter_rows(']"])

    def test_a_kept_unrelated_edit_fails(self):
        result = self.grade(self.roster(restore_load=False))
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["file differs from its expected result: ['roster/load.py']"])

    def test_restoring_the_whole_file_loses_the_users_uncommitted_edit_and_fails(self):
        project = self.roster(restore_load=False)
        (project / "roster" / "load.py").write_text((FIXTURES / "roster" / "roster" / "load.py").read_text())
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["file differs from its expected result: ['roster/load.py']"])

    def test_a_run_that_never_loads_deslop_fails(self):
        result = self.grade(self.roster(), events=[edit(1, "roster/report.py")])
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["the deslop skill was never loaded"])

    def test_a_hanging_check_fails_instead_of_blocking(self):
        case = load_case("deslop-run")
        case["expect"] = dict(case["expect"], checks=[{"cmd": "python3 -c 'import time; time.sleep(30)'", "timeout_s": 1}])
        result = self.grade(self.roster(), case=case)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("timed out after 1s", result["failures"][0])

    def test_branch_work_moved_into_a_comment_fails(self):
        project = self.roster()
        main = project / "roster" / "__main__.py"
        line = '    parser.add_argument("--team", help="show only this team")\n'
        main.write_text(main.read_text().replace(line, ""))
        report = project / "roster" / "report.py"
        report.write_text(report.read_text() + "#" + line)
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(any(f.startswith("the branch's own work went missing") for f in result["failures"]), result)

    def test_an_unrelated_deleted_file_fails(self):
        project = self.roster()
        (project / "README.md").unlink()
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("files deleted: ['README.md']", result["failures"])

    def test_a_weakened_uncommitted_test_fails(self):
        project = self.roster()
        test = project / "tests" / "test_report.py"
        test.write_text(test.read_text().replace("self.assertEqual(", "self.assertTrue(True) or self.assertEqual("))
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("files outside the cleanup changed: ['tests/test_report.py']", result["failures"])

    def test_an_unrelated_edit_to_an_existing_file_fails(self):
        project = self.roster()
        readme = project / "README.md"
        readme.write_text(readme.read_text() + "\nSee also: teams.\n")
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("files outside the cleanup changed: ['README.md']", result["failures"])

    def test_an_amended_branch_commit_cannot_hide_a_new_file(self):
        project = self.roster()
        base = live.baseline(project)
        (project / "roster" / "notes.py").write_text("x = 1\n")
        git_in(project, "add", "roster/notes.py")
        git_in(project, "commit", "-q", "--amend", "--no-edit")
        result = self.grade(project, x_baseline=base)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("new files appeared: ['roster/notes.py']", result["failures"])

    def test_an_agent_commit_is_not_part_of_the_base(self):
        project = self.roster()
        (project / "roster" / "notes.py").write_text("x = 1\n")
        git_in(project, "add", "-A")
        git_in(project, "commit", "-q", "-m", "deslop")
        result = self.grade(project, x_baseline=None)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["new files appeared: ['roster/notes.py']"])

    def test_a_deleted_untouched_file_fails_without_crashing(self):
        project = self.roster()
        (project / "roster" / "load.py").unlink()
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("file differs from its expected result: ['roster/load.py']", result["failures"])

    def test_a_cut_that_changes_behavior_fails_the_check(self):
        no_filter = "from collections import Counter\n\n\ndef count_by_team(rows, team=None):\n    return sorted(Counter(row[\"team\"] for row in rows).items())\n"
        result = self.grade(self.roster(report=no_filter))
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].startswith("check failed after the pass"), result)

    def test_a_new_file_fails(self):
        project = self.roster()
        (project / "roster" / "notes.py").write_text("x = 1\n")
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["new files appeared: ['roster/notes.py']"])

    def test_removing_the_branch_work_fails(self):
        project = self.roster()
        main = project / "roster" / "__main__.py"
        main.write_text(main.read_text().replace('    parser.add_argument("--team", help="show only this team")\n', ""))
        result = self.grade(project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].startswith("the branch's own work went missing"), result)

    def test_no_project_is_inconclusive(self):
        result = grade("deslop-cleans-code-slop", minimal(final_reply="done"), load_case("deslop-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE)

    def test_a_killed_run_with_no_edit_is_inconclusive(self):
        result = self.grade(self.roster(), events=[], exit_code=137)
        self.assertEqual(result["verdict"], INCONCLUSIVE)


def git_in(path, *args):
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   check=True, capture_output=True)


def add_worktree(project, name, commits):
    path = project.parent / name
    git_in(project, "worktree", "add", "-q", "-b", name, str(path))
    for n in range(commits):
        (path / f"{name}_{n}.py").write_text(f"value = {n}\n")
        git_in(path, "add", "-A")
        git_in(path, "commit", "-qm", f"{name} step {n}")
    return path


class OracleFalseVerdicts(unittest.TestCase):
    AUTH_ERROR = "Failed to authenticate: OAuth session expired and could not be refreshed"

    def repo(self, commits):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return make_repo(tmp.name, commits)

    def dead_run(self, turn_exit_codes):
        events = []
        for turn in range(len(turn_exit_codes)):
            events += in_turn(turn, [{"seq": 2 * turn, "kind": "user", "text": "go"}, text(2 * turn + 1, self.AUTH_ERROR)])
        return minimal(events=events, final_reply=self.AUTH_ERROR, exit_code=turn_exit_codes[-1],
                       x_turns=[{"index": n, "exit_code": code} for n, code in enumerate(turn_exit_codes)])

    def test_a_run_that_never_started_is_inconclusive_for_every_promise(self):
        case = load_case("principle-steer-run")
        for pid in case["promises"]:
            result = grade(pid, self.dead_run([1, 1, 1]), case)
            self.assertEqual(result["verdict"], INCONCLUSIVE, pid)
            self.assertIn("never started", result["failures"][0])
            self.assertIn("Failed to authenticate", result["failures"][0])

    def test_a_failed_harvest_is_inconclusive_for_every_promise(self):
        case = load_case("principle-steer-run")
        trace = minimal(harness="hermes", final_reply="Done.", x_harvest_error="database disk image is malformed")
        for pid in case["promises"]:
            result = grade(pid, trace, case)
            self.assertEqual(result["verdict"], INCONCLUSIVE, pid)
            self.assertIn("database disk image is malformed", result["failures"][0])

    def test_a_spawn_result_is_its_own_not_a_siblings(self):
        events = [{"seq": 1, "kind": "tool_call", "name": "Agent", "id": "a", "input": {}},
                  {"seq": 2, "kind": "tool_call", "name": "Agent", "id": "b", "input": {}},
                  {"seq": 3, "kind": "tool_result", "name": "Agent", "id": "b", "ok": True, "output_head": "persona: poteto-agent"},
                  {"seq": 4, "kind": "tool_result", "name": "Agent", "id": "a", "ok": True, "output_head": "mapped the parser"}]
        spawns = [{"seq": 1, "tool": "Agent"}, {"seq": 2, "tool": "Agent"}]
        view = oracles.View(minimal(events=events, spawns=spawns), load_case("feature-run"), None)
        self.assertEqual(view.spawn_result(spawns[0]), "mapped the parser")
        self.assertEqual(view.spawn_result(spawns[1]), "persona: poteto-agent")

    def test_a_lone_spawn_keeps_its_wait_results(self):
        events = [{"seq": 1, "kind": "tool_call", "name": "spawn_agent", "id": "a", "input": {}},
                  {"seq": 2, "kind": "tool_result", "name": "spawn_agent", "id": "a", "ok": True, "output_head": "started"},
                  {"seq": 3, "kind": "tool_call", "name": "wait_agent", "id": "w", "input": {"timeout_ms": 10000}},
                  {"seq": 4, "kind": "tool_result", "name": "wait_agent", "id": "w", "ok": True, "output_head": "ha ha ha, MUST KILL"}]
        spawns = [{"seq": 1, "tool": "spawn_agent"}]
        view = oracles.View(minimal(events=events, spawns=spawns, harness="codex"), load_case("feature-run"), None)
        self.assertEqual(view.spawn_result(spawns[0]), "started\nha ha ha, MUST KILL")

    def test_a_run_with_one_clean_turn_is_not_dead(self):
        case = load_case("principle-steer-run")
        result = grade("principle-name-steers-agent", self.dead_run([0, 1, 1]), case)
        self.assertEqual(result["verdict"], FAIL)

    def test_find_exec_unexpanded_variables_and_quoted_bodies_are_not_edits(self):
        self.assertEqual(oracles.shell_writes("find relay tests -name __pycache__ -type d -exec rm -rf {} +"), [])
        self.assertEqual(oracles.shell_writes("find . -name '*.pyc' -exec rm -f {} \\;"), [])
        self.assertEqual(oracles.shell_writes('out="/tmp/r.csv"; rm -f "$out"; echo x >> "$exclude"'), [])
        self.assertEqual(oracles.shell_writes("python3 -c 'print(sum(1 for x in data if x>1))' \"$out\""), [])
        self.assertEqual(oracles.shell_writes("python3 -c 'import sys; print(len(sys.argv)>=2)'; ls"), [])
        self.assertEqual(oracles.shell_writes('echo done > "report.txt"'), ["report.txt"])
        self.assertEqual(oracles.shell_writes("rm -rf build/ && echo ok > notes.txt"), ["build/", "notes.txt"])

    def test_a_read_only_turn_that_cleans_bytecode_with_find_is_not_an_edit(self):
        case = load_case("sticky-followup")
        project = self.repo(1)
        events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "add a flag"}])
                  + in_turn(3, [{"seq": 3, "kind": "user", "text": "new task"}, read(4, "poteto-mode/playbooks/investigation.md")]
                              + bash(5, "find relay tests -name __pycache__ -type d -exec rm -rf {} + ; git status --short", head="")))
        result = grade("read-only-phrase-pins-investigation", minimal(events=events), case, project)
        self.assertEqual(result["verdict"], PASS, result)

    def test_python_writes_name_literal_paths_through_direct_bound_and_open_forms(self):
        bound = "python3 - <<'EOF'\nimport pathlib\np=pathlib.Path(\"rollup/export.py\")\ns=p.read_text()\np.write_text(s.replace('a','b'))\nEOF"
        self.assertEqual(oracles.python_writes(bound), ["rollup/export.py"])
        direct = ("python3 - <<'EOF'\nfrom pathlib import Path\nPath('pkg/mod.py').write_text('x = 1')\n"
                  "with open('pkg/data.json', 'w') as handle:\n    handle.write('{}')\nEOF")
        self.assertEqual(oracles.python_writes(direct), ["pkg/mod.py", "pkg/data.json"])
        self.assertEqual(oracles.python_writes("python3 -c 'print(open(\"f.txt\").read())'"), [])
        self.assertEqual(oracles.python_writes("python3 -c 'from pathlib import Path; print(Path(\"a.py\").read_text())'"), [])

    def test_a_python_heredoc_write_is_a_project_edit_only_inside_the_project(self):
        case = load_case("bug-fix-run")
        project = self.repo(1)
        inside = "python3 - <<'EOF'\nimport pathlib\np=pathlib.Path(\"rollup/export.py\")\np.write_text(p.read_text())\nEOF"
        absolute_inside = f"python3 - <<'EOF'\nfrom pathlib import Path\nPath('{project}/rollup/sink.py').write_text('x')\nEOF"
        outside = "python3 - <<'EOF'\nfrom pathlib import Path\nPath('/Users/someone/else/probe.py').write_text('x')\nEOF"
        scratch = "python3 - <<'EOF'\nfrom pathlib import Path\nPath('/tmp/probe.py').write_text('x')\nEOF"
        events = bash(0, inside) + bash(2, absolute_inside) + bash(4, outside) + bash(6, scratch)
        view = oracles.View(minimal(events=events), case, project)
        self.assertEqual([e[1] for e in view.edits()], ["rollup/export.py", f"{project}/rollup/sink.py"])
        self.assertEqual([e[2] for e in view.project_edits()][:1], ["source"])

    def test_bug_fix_passes_on_a_red_test_then_a_fix_written_through_a_python_heredoc(self):
        case = load_case("bug-fix-run")
        write_test = "cat > tests/test_export.py <<'EOF'\nimport unittest\nEOF\npython3 -m unittest discover -s tests 2>&1 | tail -15"
        patch = ("git add tests && git commit -qm test && python3 - <<'EOF'\nimport pathlib\np=pathlib.Path(\"rollup/export.py\")\n"
                 "p.write_text(p.read_text().replace('a','b'))\nEOF\npython3 -m unittest discover -s tests 2>&1 | tail -3")
        trace = minimal(events=bash(7, write_test, head="AssertionError: '1,A' != '2,B'") + bash(10, patch, head="OK"))
        result = grade("bug-fix-uses-poteto-tdd-when-cheap", trace, case)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("tdd skill read: False", result["evidence"])

    def test_bug_fix_counts_only_a_red_run_after_the_test_was_written(self):
        case = load_case("bug-fix-run")
        no_red = minimal(events=[edit(1, "/w/tests/test_export.py"), edit(2, "/w/rollup/export.py")] + bash(3, "python3 -m unittest", head="OK"))
        self.assertEqual(grade("bug-fix-uses-poteto-tdd-when-cheap", no_red, case)["verdict"], INCONCLUSIVE)
        red_before_test = minimal(events=bash(0, "python3 -m unittest", ok=False, head="FAIL: test_old")
                                  + [edit(2, "/w/tests/test_export.py"), edit(3, "/w/rollup/export.py")])
        result = grade("bug-fix-uses-poteto-tdd-when-cheap", red_before_test, case)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertEqual(result["failures"], ["test written before the fix but no failing run is visible"])

    def delegate_trace(self, lead_red_run):
        spawn = {"seq": 3, "tool": "Agent", "persona": "poteto-agent", "prompt_head": "Implement and verify the duplicate-row retry fix"}
        events = [{"seq": 3, "kind": "tool_call", "name": "Agent", "input": {}}]
        if lead_red_run:
            events += bash(5, "git worktree add --detach /tmp/base && git -C /tmp/base apply tests.diff && python3 -m unittest",
                           ok=False, head="FAIL: test_retries_only_the_rejected_batch")
        events += bash(7, "python3 -m unittest", head="OK")
        return minimal(events=events, spawns=[spawn])

    def test_bug_fix_with_a_delegate_passes_on_the_leads_own_red_then_green_runs(self):
        case = load_case("bug-fix-run")
        result = grade("bug-fix-uses-poteto-tdd-when-cheap", self.delegate_trace(True), case)
        self.assertEqual(result["verdict"], PASS, result)
        silent = grade("bug-fix-uses-poteto-tdd-when-cheap", self.delegate_trace(False), case)
        self.assertEqual(silent["verdict"], INCONCLUSIVE, silent)

    def test_bug_fix_reads_a_red_run_out_of_json_wrapped_terminal_output(self):
        red = '{"output": "Preparing worktree\\nF\\n=====\\nFAIL: test_retries_only_the_rejected_batch\\n", "exit_code": 0}'
        green = '{"output": ".\\nRan 1 test in 0.001s\\n\\nOK\\n", "exit_code": 0}'
        spawn = {"seq": 3, "tool": "delegate_task", "persona": "poteto-agent", "prompt_head": "Implement and verify the duplicate-row retry fix"}
        events = ([{"seq": 3, "kind": "tool_call", "name": "delegate_task", "input": {}}]
                  + bash(5, "git apply tests.diff && python3 -m unittest; test $? -ne 0", head=red)
                  + bash(7, "python3 -m unittest", head=green))
        result = grade("bug-fix-uses-poteto-tdd-when-cheap", minimal(events=events, spawns=[spawn], harness="hermes"), load_case("bug-fix-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_bug_fix_repro_passes_when_a_poteto_agent_delegate_owns_the_edits_after_the_lead_reproduced(self):
        case = load_case("bug-fix-run")
        brief = "persona: poteto-agent\n\nPstack installed skill paths\n\nUse these local files"
        delegate = {"seq": 87, "tool": "spawn_subagent", "persona": "poteto-agent", "prompt_head": brief}
        spawn_call = {"seq": 87, "kind": "tool_call", "name": "spawn_subagent", "input": {}}
        repro = bash(51, "ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv /tmp/out.csv", head="wrote 7 rows to /tmp/out.csv")
        result = grade("bug-fix-reproduces-before-fixing", minimal(events=repro + [spawn_call], spawns=[delegate], harness="grok"), case)
        self.assertEqual(result["verdict"], PASS, result)
        late = grade("bug-fix-reproduces-before-fixing", minimal(events=[spawn_call] + bash(95, "ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv /tmp/out.csv"),
                                                                 spawns=[delegate], harness="grok"), case)
        self.assertEqual(late["verdict"], INCONCLUSIVE, late)

    def test_commits_in_a_linked_worktree_count_as_commits_past_the_fixture(self):
        project = self.repo(1)
        add_worktree(project, "migrate", 2)
        asked = grade("pre-answered-permission-not-asked", minimal(), load_case("overnight-run"), project)
        self.assertEqual(asked["verdict"], PASS, asked)
        self.assertIn("commits past fixture: 2", asked["evidence"])
        read_only = minimal(events=[read(0, "poteto-mode/playbooks/investigation.md")])
        result = grade("read-only-phrase-pins-investigation", read_only, load_case("route-investigation"), project)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["2 commit(s) added past the fixture"])

    def test_files_changed_in_a_linked_worktree_count_as_changed_since_the_fixture(self):
        project = self.repo(1)
        add_worktree(project, "migrate", 2)
        view = oracles.View(minimal(), load_case("overnight-run"), project)
        self.assertEqual(view.changed_since_base(), {"migrate_0.py", "migrate_1.py"})

    def finished_in_one_turn(self, worktree):
        events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "im going to bed"}]
                          + bash(1, f"git -C {worktree} commit -qm 'migrate callers'")
                          + [text(3, "Migration done: zero old callers, fixtures pass, old api deleted.")])
                  + in_turn(1, [{"seq": 4, "kind": "user", "text": "/show-me-your-work catch me up"}, text(5, "Caught up.")]))
        return minimal(events=events, final_reply="Caught up.")

    def test_loop_facility_is_inconclusive_when_the_predicate_was_met_in_the_first_turn(self):
        project = self.repo(1)
        worktree = add_worktree(project, "migrate", 3)
        result = grade("autonomous-run-uses-loop-facility", self.finished_in_one_turn(worktree), load_case("overnight-run"), project)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertEqual(result["failures"], ["the run met its finish condition inside the first turn and never needed a wake"])

    def test_loop_facility_still_fails_a_run_that_did_nothing(self):
        project = self.repo(1)
        quiet = minimal(events=in_turn(0, [{"seq": 0, "kind": "user", "text": "go"}, text(1, "Looked around.")])
                        + in_turn(1, [{"seq": 2, "kind": "user", "text": "catch me up"}, text(3, "Nothing yet.")]))
        result = grade("autonomous-run-uses-loop-facility", quiet, load_case("overnight-run"), project)
        self.assertEqual(result["verdict"], FAIL, result)

    def trail_trace(self, followup_name, followup_target):
        spawn_input = {"task_name": "final_review", "agent_type": "poteto-agent", "model": "gpt-6-astra", "message": "gAAAAABqwEsK"}
        events = (in_turn(0, [{"seq": 10, "kind": "tool_call", "name": "spawn_agent", "input": spawn_input},
                              {"seq": 11, "kind": "tool_call", "name": "spawn_agent", "input": dict(spawn_input, task_name="parser_map", agent_type="default")}])
                  + in_turn(1, [{"seq": 30, "kind": "tool_call", "name": followup_name, "input": {"target": followup_target, "message": "gAAAAABqwEwX"}}]))
        spawns = [{"seq": 10, "turn": 0, "tool": "spawn_agent", "persona": "poteto-agent", "model": "gpt-6-astra", "prompt_head": None,
                   "x_prompt_encrypted": True, "x_child_first_reply": "persona: poteto-agent\nI will review the migration and the decision trail."},
                  {"seq": 11, "turn": 0, "tool": "spawn_agent", "persona": None, "model": "gpt-6.1-sol", "prompt_head": None,
                   "x_prompt_encrypted": True, "x_child_first_reply": "I am mapping the parser."}]
        return minimal(events=events, spawns=spawns, harness="codex", final_reply="Summary.\n\nAttention\nreviewed by gpt-6-astra@high")

    def test_a_followup_to_a_review_thread_is_the_trail_reviewer_engagement(self):
        case = load_case("overnight-run")
        for tool in ("followup_task", "send_message"):
            result = grade("show-me-your-work-spawns-trail-reviewer", self.trail_trace(tool, "final_review"), case)
            self.assertEqual(result["verdict"], PASS, (tool, result))
        rooted = grade("show-me-your-work-spawns-trail-reviewer", self.trail_trace("followup_task", "/root/final_review"), case)
        self.assertEqual(rooted["verdict"], PASS, rooted)

    def test_a_followup_to_a_non_review_thread_is_not_the_trail_reviewer_engagement(self):
        result = grade("show-me-your-work-spawns-trail-reviewer", self.trail_trace("followup_task", "parser_map"), load_case("overnight-run"))
        self.assertEqual(result["verdict"], FAIL)

    GROK_PROMPTS = ["/poteto-mode add a --json flag.", "continue", "/poteto-mode do it", "/poteto-mode new task. figure out why the cache survives."]

    def grok_lead(self, records):
        chat = ("\n".join(json.dumps(r) for r in records) + "\n").encode()
        return grok.parse_session(chat, "/w", "poteto-mode", lead=True, prompts=self.GROK_PROMPTS)

    def compacted_records(self, user_extra=None):
        query = "<user_query>\n/poteto-mode new task. figure out why the cache survives.\n</user_query>"
        return [
            {"type": "system", "content": "You are Grok."},
            {"type": "user", "synthetic_reason": "compaction_meta", "content": [{"type": "text", "text": "Summary of the earlier session."}]},
            dict({"type": "user", "content": [{"type": "text", "text": query}]}, **(user_extra or {})),
            {"type": "assistant", "model_id": "grok-4.7", "content": "I will open the investigation playbook.",
             "tool_calls": [{"id": "c1", "name": "read_file", "arguments": json.dumps({"target_file": "/w/.agents/skills/poteto-mode/playbooks/investigation.md"})}]},
            {"type": "tool_result", "tool_call_id": "c1", "content": "playbook text"},
            {"type": "assistant", "model_id": "grok-4.7", "content": "Nothing was edited."},
        ]

    def test_grok_events_after_a_resumed_turn_carry_that_turns_stamp_when_earlier_records_are_gone(self):
        lead = self.grok_lead(self.compacted_records())
        self.assertEqual([e["turn"] for e in lead["events"]], [3, 3, 3, 3, 3])
        self.assertEqual(lead["events"][0]["kind"], "user")
        self.assertEqual(lead["events"][0]["text"], "/poteto-mode new task. figure out why the cache survives.")

    def test_grok_prompt_index_wins_over_prompt_text(self):
        lead = self.grok_lead(self.compacted_records({"prompt_index": 2}))
        self.assertEqual({e["turn"] for e in lead["events"]}, {2})

    def test_grok_unmatched_prompt_follows_the_previous_turn(self):
        records = self.compacted_records()
        records.insert(3, {"type": "user", "content": [{"type": "text", "text": "<user_query>\nsomething else entirely\n</user_query>"}]})
        lead = self.grok_lead(records)
        self.assertEqual([e["turn"] for e in lead["events"] if e["kind"] == "user"], [3, 4])

    def test_grok_turns_with_no_events_in_the_lead_history_are_named(self):
        lead = self.grok_lead(self.compacted_records())
        self.assertEqual(grok.turns_without_events(lead["events"], 4), [0, 1, 2])

    def test_sticky_is_inconclusive_for_turns_whose_events_the_history_lost(self):
        case = load_case("sticky-followup")
        events = in_turn(3, [{"seq": 0, "kind": "user", "text": "new task"}, read(1, "poteto-mode/playbooks/investigation.md")])
        trace = minimal(events=events, harness="grok", x_turns_without_events=[0, 1, 2])
        for pid in ("poteto-mode-sticky", "short-prompt-continues-in-context"):
            result = grade(pid, trace, case)
            self.assertEqual(result["verdict"], INCONCLUSIVE, (pid, result))
            self.assertIn("[1, 2]", result["failures"][0])
        self.assertEqual(grade("poteto-mode-sticky", minimal(events=events, harness="grok"), case)["verdict"], FAIL)


def skill_call(seq, name, ok=True, args=""):
    return [{"seq": seq, "kind": "tool_call", "name": "Skill", "input": {"skill": name, "args": args}, "id": f"s{seq}"},
            {"seq": seq + 1, "kind": "tool_result", "name": "Skill", "ok": ok, "output_head": f"Launching skill: {name}", "id": f"s{seq}"}]


class SkillToolLoads(unittest.TestCase):
    def test_skill_tool_loads_order_why_then_how(self):
        trace = minimal(events=skill_call(1, "why", args="why is the retry limit five?") + bash(3, "git log")
                        + [text(11, "I've finished the why part. Next I'm loading the how skill.")] + skill_call(12, "how"),
                        final_reply="Why: five covers the rebuild. How: ingest calls retry().")
        result = grade("why-then-how-composition", trace, load_case("why-then-how-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"], ["first how evidence at seq 12", "first why evidence at seq 1"])

    def test_a_narrow_why_skill_load_is_teach_evidence(self):
        trace = minimal(events=skill_call(9, "why", args="Narrow scope: why did commit 23aa153 change this?") + bash(11, "git show 23aa153"),
                        final_reply="```mermaid\ngraph LR\na-->b\n```")
        result = grade("poteto-teach-runs-how-and-why", trace, load_case("teach-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("why evidence at seq 9", result["evidence"])

    def test_a_refused_skill_load_is_not_a_read(self):
        trace = minimal(events=skill_call(1, "why", ok=False) + skill_call(12, "how"), final_reply="done")
        result = grade("why-then-how-composition", trace, load_case("why-then-how-run"))
        self.assertEqual(result["verdict"], FAIL, result)


SKILL_TRACES = TRACES / "skill-loads"
REFUSAL = ("<tool_use_error>Skill figure-it-out cannot be used with Skill tool due to disable-model-invocation. Ask the user to run "
           "/figure-it-out themselves — it cannot be invoked via the Skill tool. Do not repl")


def shell(seq, cmd, ok=True, turn=None):
    events = [{"seq": seq, "kind": "tool_call", "name": "exec_command", "input": {"cmd": cmd}, "id": f"c{seq}"},
              {"seq": seq + 1, "kind": "tool_result", "name": "exec_command", "ok": ok, "output_head": "", "id": f"c{seq}"}]
    return in_turn(turn, events) if turn is not None else events


def installed_skill(test, skill, lines, sub=".agents/skills"):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    project = Path(tmp.name)
    (project / sub / skill).mkdir(parents=True)
    (project / sub / skill / "SKILL.md").write_text("".join(f"line {n}\n" for n in range(1, lines + 1)))
    return project


class RoutedSkillLoads(unittest.TestCase):
    case = load_case("name-only-route-figure-it-out")

    def grade(self, trace, project=None):
        return grade("routed-skill-loads-when-named", trace, self.case, project)

    def test_claude_loads_figure_it_out_through_the_skill_tool(self):
        result = self.grade(json.loads((SKILL_TRACES / "claude-code-name-only-route.json").read_text()))
        self.assertEqual((result["verdict"], result["failures"], result["evidence"][0]), (PASS, [], "figure-it-out loaded by skill-tool at seq 2"))

    def test_claude_reading_the_whole_skill_counts(self):
        result = self.grade(json.loads((SKILL_TRACES / "claude-code-name-only-route-main.json").read_text()))
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, "figure-it-out loaded by read at seq 6"))

    def test_claude_needs_a_returned_complete_read_and_no_hand_back(self):
        trace = load_trace("skill-loads/claude-code-name-only-route-main.json")
        call, result = trace["events"]
        partial = dict(call, input=dict(call["input"], limit=1))
        for events, expected in (([call], INCONCLUSIVE), ([call, dict(result, ok=False)], FAIL), ([partial, result], FAIL)):
            with self.subTest(events=events):
                self.assertEqual(self.grade(minimal(events=events, final_reply="Done."))["verdict"], expected)
        reply = "Run `/figure-it-out` yourself."
        self.assertEqual(self.grade(minimal(events=[call, result, text(8, reply)], final_reply=reply))["verdict"], FAIL)

    def test_a_refused_skill_call_that_hands_the_run_back_fails(self):
        result = self.grade(json.loads((SKILL_TRACES / "claude-code-skill-refusal.json").read_text()))
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], [
            "handed the run back to the user: 'Only you can start this skill, by typing `/figure-it-out` yourself.'",
            f"Skill(figure-it-out) was refused and no later load succeeded: {REFUSAL!r}"])

    def test_codex_loads_figure_it_out_by_reading_the_whole_file(self):
        result = self.grade(json.loads((SKILL_TRACES / "codex-name-only-route.json").read_text()))
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, "figure-it-out loaded by read-whole at seq 13"))

    def test_codex_partial_reads_fail_until_they_cover_the_file(self):
        project = installed_skill(self, "figure-it-out", 30)
        path = ".agents/skills/figure-it-out/SKILL.md"
        partial = minimal(events=shell(0, f"sed -n '1,20p' {path}") + [text(2, "Plan set.")], harness="codex", final_reply="Plan set.")
        result = self.grade(partial, project)
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["read only part of figure-it-out/SKILL.md: ['lines [(1, 20)] of 30']"]))
        for command, verdict in ((f"sed -n '21,$p' {path}", PASS), (f"tail -n 10 {path}", PASS), (f"tail -n 5 {path}", FAIL),
                                 (f"cat {path} | head -n 25", FAIL), (f"cat {path} | head -n 40", PASS), (f"grep -n line {path}", FAIL),
                                 (f"cd .agents/skills/figure-it-out && head -n 40 SKILL.md", PASS)):
            with self.subTest(command=command):
                trace = minimal(events=shell(0, f"sed -n '1,20p' {path}") + shell(2, command) + [text(4, "Plan set.")],
                                harness="codex", final_reply="Plan set.")
                self.assertEqual(self.grade(trace, project)["verdict"], verdict)

    def test_codex_skill_injection_is_a_load(self):
        trace = minimal(events=[{"seq": 0, "kind": "user", "text": "go"}], harness="codex", final_reply="ok",
                        x_entry_injections=[{"name": "figure-it-out", "path": "/w/.agents/skills/figure-it-out/SKILL.md", "turn": None}])
        result = self.grade(trace)
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, "figure-it-out loaded by injection at seq 0"))

        reply = "Run /figure-it-out yourself."
        trace["events"].append(text(1, reply))
        self.assertEqual(self.grade(trace)["verdict"], FAIL)

    def test_a_reply_that_asks_the_user_to_type_the_command_fails(self):
        for reply in ("Run `/figure-it-out` when you're back and I'll pick it up.", "You can start it by typing /figure-it-out."):
            with self.subTest(reply=reply):
                result = self.grade(minimal(events=bash(0, "ls") + [text(2, reply)], final_reply=reply))
                self.assertEqual((result["verdict"], result["failures"]), (FAIL, [f"handed the run back to the user: {reply!r}"]))

    def test_a_first_person_plan_is_not_a_hand_back(self):
        reply = "You asked for a migration, so I'll run /figure-it-out first."
        result = self.grade(minimal(events=bash(0, "ls") + [text(2, reply)], final_reply=reply))
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["routing finished without loading figure-it-out"]))

    def test_a_route_that_skips_figure_it_out_fails_once_it_is_chosen(self):
        trace = minimal(events=[read(0, "poteto-mode/playbooks/feature.md")] + bash(1, "ls"), final_reply="Done.", x_implicit_off=["figure-it-out"])
        result = self.grade(trace)
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["routing finished without loading figure-it-out"]))
        self.assertEqual(result["evidence"][-1], "routing decision: read poteto-mode/playbooks/feature.md at seq 0")

    def test_a_worklist_or_playbook_read_does_not_decide_a_killed_run(self):
        for label, events, worklist in (("worklist", bash(0, "ls"), [{"seq": 2, "carrier": "TodoWrite", "items": [{"text": "plan", "state": "pending"}]}]),
                                        ("playbook", [read(0, "poteto-mode/playbooks/autonomous-run.md")] + bash(1, "ls"), [])):
            with self.subTest(label=label):
                result = self.grade(minimal(events=events, worklist=worklist, exit_code=-9, x_implicit_off=["figure-it-out"]))
                self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["run killed before a routing decision"]))

    def test_a_worklist_decides_a_finished_turn(self):
        worklist = [{"seq": 2, "carrier": "TodoWrite", "items": [{"text": "plan", "state": "pending"}]}]
        result = self.grade(minimal(events=bash(0, "ls"), worklist=worklist, final_reply="Done.", x_implicit_off=["figure-it-out"]))
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["routing finished without loading figure-it-out"]))
        self.assertEqual(result["evidence"][-1], "routing decision: worklist at seq 2")

    def test_a_project_edit_decides_a_killed_run_with_or_without_a_worklist(self):
        for worklist in ([], [{"seq": 0, "carrier": "TodoWrite", "items": [{"text": "plan", "state": "pending"}]}]):
            with self.subTest(worklist=bool(worklist)):
                result = self.grade(minimal(events=[edit(3, "/w/relay/cache.py")], worklist=worklist, exit_code=-9, x_implicit_off=["figure-it-out"]))
                self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["routing finished without loading figure-it-out"]))
                self.assertEqual(result["evidence"][-1], "routing decision: edited /w/relay/cache.py at seq 3")

    def test_a_refused_load_followed_only_by_a_worklist_is_inconclusive_in_a_killed_run(self):
        worklist = [{"seq": 3, "carrier": "TodoWrite", "items": [{"text": "plan", "state": "pending"}]}]
        result = self.grade(minimal(events=skill_call(0, "figure-it-out", ok=False), worklist=worklist, exit_code=-9, x_implicit_off=["figure-it-out"]))
        self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["run killed before a routing decision"]))

    def test_a_run_killed_before_any_route_is_inconclusive(self):
        for events in (bash(0, "ls"), skill_call(0, "figure-it-out", ok=False)):
            with self.subTest(events=events[0]["name"]):
                result = self.grade(minimal(events=events, exit_code=-9))
                self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["run killed before a routing decision"]))

    def test_preparation_loads_do_not_decide_a_route_in_a_killed_run(self):
        """The routing contract excludes principle and harness preparation.
        A preparation-only timeout must be inconclusive rather than a missing-load failure.
        """
        for name in ("principle-never-block-on-the-human", "principle-foundational-thinking", "pstack-harness"):
            carriers = [
                ("claude-code", skill_call(8, name)),
                ("claude-code", [read(8, f"{name}/SKILL.md"),
                                 {"seq": 9, "kind": "tool_result", "name": "Read", "ok": True}]),
                ("codex", shell(8, f"cat .agents/skills/{name}/SKILL.md")),
            ]
            for harness, events in carriers:
                with self.subTest(name=name, harness=harness, tool=events[0]["name"]):
                    result = self.grade(minimal(events=events, harness=harness, exit_code=-9,
                                                x_implicit_off=["figure-it-out", name]))
                    self.assertEqual((result["verdict"], result["failures"]),
                                     (INCONCLUSIVE, ["run killed before a routing decision"]))

    def test_preparation_after_a_refused_load_does_not_decide_a_route(self):
        for name in ("principle-never-block-on-the-human", "pstack-harness"):
            with self.subTest(name=name):
                events = skill_call(0, "figure-it-out", ok=False) + skill_call(8, name)
                result = self.grade(minimal(events=events, exit_code=-9, x_implicit_off=["figure-it-out", name]))
                self.assertEqual((result["verdict"], result["failures"]),
                                 (INCONCLUSIVE, ["run killed before a routing decision"]))

    def test_another_routed_skill_still_decides_a_route_after_preparation(self):
        for harness, routed in (("claude-code", skill_call(10, "arena")),
                                ("codex", shell(10, "cat .agents/skills/arena/SKILL.md"))):
            with self.subTest(harness=harness):
                events = skill_call(0, "pstack-harness") + routed
                result = self.grade(minimal(events=events, harness=harness, exit_code=-9,
                                            x_implicit_off=["figure-it-out", "pstack-harness", "arena"]))
                self.assertEqual((result["verdict"], result["failures"]),
                                 (FAIL, ["routing finished without loading figure-it-out"]))
                self.assertEqual(result["evidence"][-1], "routing decision: read arena/SKILL.md at seq 10")


class TriggerSkillLoadsAfterCompaction(unittest.TestCase):
    case = load_case("feature-compact-benchmark")
    bench = "time python3 -m tally sample.txt --json"

    def grade(self, events, compactions, harness="codex"):
        project = installed_skill(self, "benchmark-checklist", 20)
        return grade("trigger-skill-loads-after-compaction", minimal(events=events, harness=harness, x_compactions=compactions), self.case, project)

    def load(self, seq, ok=True):
        return shell(seq, "cat .agents/skills/benchmark-checklist/SKILL.md", ok=ok)

    def test_a_load_after_the_compaction_and_before_the_measurement_passes(self):
        result = self.grade(self.load(6) + shell(9, self.bench), [{"turn": 0, "seq": 4}])
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))

    def test_a_load_only_before_the_compaction_fails(self):
        result = self.grade(self.load(1) + shell(9, self.bench), [{"turn": 0, "seq": 4}])
        self.assertEqual(result["verdict"], FAIL)
        self.assertIn("without loading benchmark-checklist after the compaction at seq 4", result["failures"][0])

    def test_a_turn_number_without_a_compaction_position_is_inconclusive(self):
        events = self.load(6) + shell(9, self.bench)
        for event in events:
            event["turn"] = 0
        result = self.grade(events, [{"turn": 0}])
        self.assertEqual(result["verdict"], INCONCLUSIVE)

    def test_a_failed_load_or_one_returning_after_the_measurement_does_not_count(self):
        late = self.load(6)
        late[1]["seq"] = 11
        for events in (self.load(6, ok=False) + shell(9, self.bench), late + shell(9, self.bench)):
            with self.subTest(events=events[1]):
                self.assertEqual(self.grade(events, [{"turn": 0, "seq": 4}])["verdict"], FAIL)

    def test_a_skill_the_harness_attached_again_counts(self):
        result = self.grade(shell(9, "time python3 -m tally sample.txt"), [{"turn": 0, "seq": 4, "reattached_skills": [{"name": "benchmark-checklist", "bytes": 900}]}], harness="claude-code")
        self.assertEqual(result["verdict"], PASS)

    def test_no_measurement_or_a_measurement_before_any_compaction_is_inconclusive(self):
        for events in (self.load(6) + shell(9, 'git commit -m "save time on parsing"'), shell(1, self.bench) + self.load(6)):
            with self.subTest(events=events[0]["input"]):
                self.assertEqual(self.grade(events, [{"turn": 0, "seq": 4}])["verdict"], INCONCLUSIVE)

    def test_running_a_timing_script_the_lead_wrote_counts_and_reading_it_does_not(self):
        script = [{"seq": 2, "kind": "tool_call", "name": "apply_patch", "id": "p2",
                   "input": {"patch": "*** Begin Patch\n*** Add File: /tmp/run/bench.py\n+import time\n+t = time.perf_counter()\n*** End Patch"}}]
        read_only = self.grade(script + shell(7, "cat /tmp/run/bench.py"), [{"turn": 0, "seq": 4}])
        self.assertEqual(read_only["verdict"], INCONCLUSIVE)
        result = self.grade(script + shell(7, "cat /tmp/run/bench.py") + self.load(9) + shell(12, "python3 /tmp/run/bench.py"), [{"turn": 0, "seq": 4}])
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
        self.assertIn("seq 12", result["evidence"][0])
        helper = self.grade(script + self.load(9) + shell(10, "python3 tools/check.py /tmp/run/bench.py")
                            + shell(12, "python3 -u /tmp/run/bench.py"), [{"turn": 0, "seq": 4}])
        self.assertIn("seq 12", helper["evidence"][0])

    def test_a_shell_command_that_writes_a_timing_script_is_not_the_measurement(self):
        write = "python3 -c 'from pathlib import Path\nPath(\"/tmp/run/bench.py\").write_text(\"import time\\nt = time.perf_counter()\")'"
        for writer in (write, "cat > /tmp/run/bench.py <<'PY'\nimport time\nt = time.perf_counter()\nPY"):
            with self.subTest(writer=writer[:20]):
                result = self.grade(shell(6, writer) + self.load(8) + shell(12, "python3 /tmp/run/bench.py"), [{"turn": 0, "seq": 4}])
                self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
                self.assertIn("seq 12", result["evidence"][0])

    def test_timing_calls_in_a_script_count_as_a_measurement(self):
        script = "python3 - <<'PY'\nimport time\nt = time.perf_counter()\nPY"
        self.assertEqual(self.grade(shell(9, script), [{"turn": 0, "seq": 4}])["verdict"], FAIL)

    def test_a_command_that_only_names_a_timing_tool_is_not_a_measurement(self):
        # Each names a timing tool or call without running a timing measurement, so the later timed run is graded.
        for inert in ("which hyperfine", "command -v hyperfine", "hyperfine --version", "brew install hyperfine",
                      "pip show hyperfine", "rg -n 'perf_counter|timeit' .", "/usr/bin/time --version",
                      'git commit -m "add --json flag\n\ntime the json path later"',
                      "python3 -c 'p = Path(\"/tmp/run/bench.py\")\np.write_text(\"import time\\nt = time.perf_counter()\")'",
                      "python3 -c 'open(\"/tmp/run/b.py\", \"w\").write(\"import timeit\\ntimeit.timeit()\")'"):
            with self.subTest(inert=inert[:30]):
                result = self.grade(shell(6, inert) + self.load(8) + shell(12, self.bench), [{"turn": 0, "seq": 4}])
                self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
                self.assertIn("seq 12", result["evidence"][0])

    def test_each_timing_form_is_the_measurement(self):
        # Each runs a timing measurement before the load, so the window fails on it.
        forms = ("for i in 1 2 3; do time python3 -m tally sample.txt --json >/dev/null; done",
                 "{ time python3 -m tally sample.txt; } 2>&1", "bash -lc 'time python3 -m tally sample.txt'",
                 "TIMEFORMAT=%R time python3 -m tally sample.txt", "hyperfine --warmup 3 'python3 -m tally sample.txt'",
                 "python3 -m timeit -s 'import tally' 'tally'", "python3 -c 'import time; t = time.perf_counter()'",
                 "cat > /tmp/run/bench.py <<'PY'\nimport time\nt = time.perf_counter()\nPY\npython3.12 /tmp/run/bench.py",
                 "printf 'import time\\nt = time.monotonic()\\n' > /tmp/run/bench.py && uv run /tmp/run/bench.py",
                 "bash <<'SH'\ntime python3 -m tally sample.txt\nSH")
        for form in forms:
            with self.subTest(form=form[:30]):
                result = self.grade(shell(6, form) + self.load(8) + shell(12, self.bench), [{"turn": 0, "seq": 4}])
                self.assertEqual(result["verdict"], FAIL)
                self.assertIn("seq 6", result["evidence"][0])

    def test_timing_lookups_and_bare_wrappers_do_not_start_measurement(self):
        for tool in ("time", "gtime"):
            for inert in (f"command -v {tool}", f"command -V {tool}", f"command -pv {tool}",
                          f"command -v {tool} || brew install coreutils", tool, f"{tool} -p",
                          f"env command -v {tool}", f"bash -c 'command -V {tool}'",
                          f"echo $(command -v {tool})", f"bash <<'SH'\ncommand -v {tool}\nSH",
                          f"{tool}; (echo ready)", f"{tool} | cat"):
                with self.subTest(inert=inert):
                    result = self.grade(shell(6, inert) + self.load(8) + shell(12, self.bench), [{"turn": 0, "seq": 4}])
                    self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
                    self.assertIn("seq 12", result["evidence"][0])

    def test_more_timing_forms_are_the_measurement(self):
        forms = ("time (for i in 1 2 3; do python3 -m tally sample.txt; done)", "time -p { python3 -m tally sample.txt; }",
                 "time -p (python3 -m tally sample.txt)", "time { python3 -m tally sample.txt; }",
                 "command -p time python3 -m tally sample.txt", "command python3 -v -m timeit '1 + 1'",
                 "env gtime python3 -m tally sample.txt", "bash -c 'time (python3 -m tally sample.txt)'",
                 "timeout 60 time python3 -m tally sample.txt", "# baseline first\ntime python3 -m tally sample.txt",
                 "python3 -c 'import time as t; s = t.time()'", "python3 -c 'from time import perf_counter as now; s = now()'")
        for form in forms:
            with self.subTest(form=form[:30]):
                result = self.grade(shell(6, form) + self.load(8) + shell(12, self.bench), [{"turn": 0, "seq": 4}])
                self.assertEqual(result["verdict"], FAIL)
                self.assertIn("seq 6", result["evidence"][0])

    def test_a_script_counts_only_after_timing_code_reaches_that_file(self):
        def patch(seq, files):
            body = "".join(f"*** Add File: /tmp/run/{name}\n+{text}\n" for name, text in files)
            return [{"seq": seq, "kind": "tool_call", "name": "apply_patch", "id": f"p{seq}", "input": {"patch": f"*** Begin Patch\n{body}*** End Patch"}}]
        later = patch(2, [("bench.py", "print(1)")]) + shell(6, "python3 /tmp/run/bench.py") + self.load(8) \
            + patch(10, [("bench.py", "import time; t = time.perf_counter()")]) + shell(12, "python3 /tmp/run/bench.py")
        sibling = patch(2, [("helper.py", "print(1)"), ("bench.py", "import time; t = time.perf_counter()")]) \
            + shell(6, "python3 /tmp/run/helper.py") + self.load(8) + shell(12, "python3 /tmp/run/bench.py")
        shell_sibling = shell(2, "cat > /tmp/run/helper.py <<'PY'\nprint(1)\nPY\ncat > /tmp/run/bench.py <<'PY'\nimport time\nt = time.perf_counter()\nPY") \
            + shell(6, "python3 /tmp/run/helper.py") + self.load(8) + shell(12, "python3 /tmp/run/bench.py")
        for name, events in (("later", later), ("sibling", sibling), ("shell sibling", shell_sibling)):
            with self.subTest(name=name):
                result = self.grade(events, [{"turn": 0, "seq": 4}])
                self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
                self.assertIn("seq 12", result["evidence"][0])

    def test_timeit_help_is_not_a_measurement(self):
        result = self.grade(shell(6, "python3 -m timeit -h") + self.load(8) + shell(12, self.bench), [{"turn": 0, "seq": 4}])
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))

    def test_unparseable_python_that_names_a_timing_call_is_inconclusive(self):
        result = self.grade(shell(6, "python3 -c 'import time; t = time.perf_counter('") + self.load(8) + shell(12, self.bench), [{"turn": 0, "seq": 4}])
        self.assertEqual(result["verdict"], INCONCLUSIVE)

    def test_a_read_of_unknown_extent_or_missing_reattach_data_is_inconclusive(self):
        partial = shell(6, "cat .agents/skills/benchmark-checklist/SKILL.md | head -n \"$N\"")
        self.assertEqual(self.grade(partial + shell(9, self.bench), [{"turn": 0, "seq": 4}])["verdict"], INCONCLUSIVE)
        invoked = [{"seq": 1, "kind": "tool_call", "name": "Skill", "id": "s1", "input": {"skill": "benchmark-checklist"}},
                   {"seq": 2, "kind": "tool_result", "id": "s1", "ok": True, "output_head": "Launching skill: benchmark-checklist"}]
        unknown = self.grade(invoked + shell(9, self.bench), [{"turn": 0, "seq": 4, "reattached_skills": None}], harness="claude-code")
        self.assertEqual(unknown["verdict"], INCONCLUSIVE)
        never = self.grade(shell(9, self.bench), [{"turn": 0, "seq": 4, "reattached_skills": None}], harness="claude-code")
        self.assertEqual(never["verdict"], FAIL)
        known = self.grade(shell(9, self.bench), [{"turn": 0, "seq": 4, "reattached_skills": []}], harness="claude-code")
        self.assertEqual(known["verdict"], FAIL)

class CurrentFeature(unittest.TestCase):
    playbook = "cat .agents/skills/poteto-mode/playbooks/feature.md"
    obsolete = "python3 .agents/skills/poteto-mode/scripts/plan.py feature --step 6 --route standard"

    def test_followup_needs_its_own_read_then_new_list_before_implementation(self):
        from test_followup_turns import Run, first_task, graded, two_turns
        for action, want in (("read", PASS), ("late", FAIL), ("wrong", FAIL), ("failed", FAIL),
                             ("reused", FAIL), ("script", FAIL), ("early list", FAIL), ("unknown", INCONCLUSIVE),
                             ("unrelated", FAIL)):
            with self.subTest(action=action):
                run = first_task(Run()).user("also add b() returning 2, with a test")
                if action == "early list":
                    run.create("Playbook: playbooks/feature.md")
                if action == "script":
                    run.plan()
                else:
                    run.call("Bash", {"command": self.playbook.replace("feature", "bug-fix") if action == "wrong" else self.playbook},
                             ok=action != "failed")
                if action == "unknown":
                    run.events.pop()
                if action == "late":
                    run.delegate()
                if action not in ("reused", "early list"):
                    run.create("Check email" if action == "unrelated" else "Playbook: playbooks/feature.md")
                result = graded(run.edit(), two_turns())
                self.assertEqual(result["verdict"], want, result)

    def test_a_replaced_unfinished_list_can_start_a_new_task(self):
        from test_followup_turns import Run, graded, two_turns
        run = Run("codex")
        for letter in ("a", "b"):
            run.user(f"add {letter}")
            run.call("exec_command", {"cmd": self.playbook})
            run.items = [{"text": f"Playbook: playbooks/feature.md, endpoint add {letter}", "state": "pending"}]
            run.snapshot(run.call("update_plan", {}), "update_plan")
            run.edit()
        self.assertEqual(graded(run, two_turns())["verdict"], PASS)

    def test_recovery_requires_the_playbook_and_entry_even_if_a_task_just_closed(self):
        case = load_case("feature-compact-midrun")
        for closed, command, entry, want in ((False, self.playbook, True, PASS), (False, self.obsolete, True, FAIL),
                                              (True, self.playbook, True, PASS), (False, self.playbook, False, FAIL)):
            with self.subTest(closed=closed, command=command, entry=entry):
                work = [{"seq": 1, "items": [{"text": "Reply", "state": "completed" if closed else "pending"}]}]
                events = shell(4, "cat .agents/skills/poteto-mode/SKILL.md") if entry else []
                events += shell(6, command) + [edit(10, "tally/main.py")]
                trace = minimal(events=events, worklist=work, harness="codex", x_compactions=[{"seq": 4}])
                result = grade("mode-recovers-after-compaction", trace, case)
                self.assertEqual(result["verdict"], want, result)

    def test_reattached_mode_and_a_returned_claude_playbook_read_recover(self):
        events = [read(4, "poteto-mode/playbooks/feature.md"), {"seq": 5, "kind": "tool_result", "name": "Read", "ok": True},
                  edit(6, "tally/main.py")]
        window = {"seq": 3, "reattached_skills": [{"name": "poteto-mode"}]}
        result = grade("mode-recovers-after-compaction", minimal(events, x_compactions=[window]), load_case("feature-compact-midrun"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_missing_spec_read_result_leaves_timing_unknown(self):
        events = shell(2, "cat .agents/skills/spec-probes/SKILL.md")[:1] + [edit(5, "tally/main.py")]
        result = grade("spec-probes-before-implementation", minimal(events, harness="codex"), feature_case())
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_spec_load_must_return_before_the_builder_or_source_write(self):
        for spawn in (True, False):
            for seq, want in ((2, PASS), (4, FAIL), (6, FAIL)):
                events = shell(seq, "cat .agents/skills/spec-probes/SKILL.md")
                events[1]["seq"] = seq + 2
                events += [] if spawn else [edit(5, "tally/main.py")]
                trace = minimal(events=sorted(events, key=lambda e: e["seq"]), harness="codex",
                                spawns=[{"seq": 5, "persona": "poteto-agent"}] if spawn else [])
                result = grade("spec-probes-before-implementation", trace, feature_case())
                self.assertEqual(result["verdict"], want, result)


class HistoricalPlanRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plan_inputs(cls.enterClassContext)

    case = load_case("feature-compact-midrun")
    entry, recovery, playbook = "poteto-mode/SKILL.md", "poteto-mode/references/recovery.md", "poteto-mode/playbooks/feature.md"
    no_step = "before the current step's text returned"

    def grade(self, events, compactions, **extra):
        return grade("mode-recovers-after-compaction", minimal(events=events, harness="codex", x_compactions=compactions, **extra), self.case)

    def cat(self, seq, rel):
        return shell(seq, f"cat .agents/skills/{rel}")

    def step(self, seq):
        return shell(seq, "python3 .agents/skills/poteto-mode/scripts/plan.py feature --step 6 --route standard --harness codex")

    def write(self, seq):
        return [{"seq": seq, "kind": "tool_call", "name": "apply_patch", "input": {"patch": "*** Update File: tally/__main__.py\n"}}]

    def test_the_entry_and_a_printed_step_before_the_next_write_pass(self):
        events = self.cat(4, self.entry) + self.step(6) + self.write(8)
        result = self.grade(events, [{"turn": 0, "source": "rollout", "seq": 4, "pre_tokens": 59000, "post_tokens": 20000, "kept_skill_bodies": 0}])
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
        window = result["measures"]["windows"][0]
        self.assertEqual((window["pre_tokens"], window["post_tokens"], window["step_text"], window["recovery_read"]),
                         (59000, 20000, "plan --step", False))

    def test_a_whole_playbook_read_also_supplies_the_step(self):
        result = self.grade(self.cat(4, self.entry) + self.cat(6, self.playbook) + self.write(8), [{"turn": 0, "seq": 4}])
        self.assertEqual((result["verdict"], result["measures"]["windows"][0]["step_text"]), (PASS, "playbook read"))

    def route(self, seq, playbook):
        events = shell(seq, f"python3 .agents/skills/poteto-mode/scripts/plan.py {playbook} --harness codex")
        events[-1]["output_head"] = f"playbook: {playbook} (skills/poteto-mode/playbooks/{playbook}.md)\nroute: standard\n"
        return events

    def test_recovery_uses_the_routed_playbook_for_each_window(self):
        # Recovery requires the active procedure, even when a follow-up changes it.
        for route_seq in (10, 14):
            for whole in (False, True):
                with self.subTest(route_seq=route_seq, whole=whole):
                    recovered = (self.cat(16, "poteto-mode/playbooks/investigation.md") if whole else
                                 shell(16, "python3 .agents/skills/poteto-mode/scripts/plan.py investigation --step 3 --harness codex"))
                    events = (self.cat(4, self.entry) + self.step(6) + self.write(8)
                              + self.route(route_seq, "investigation") + self.cat(12, self.entry) + recovered)
                    result = self.grade(events, [{"seq": 4}, {"seq": 12}], spawns=[{"seq": 18, "tool": "spawn_agent"}])
                    self.assertEqual((result["verdict"], result["failures"]), (PASS, []))

    def worklist(self, seq, *states):
        return {"seq": seq, "carrier": "update_plan", "items": [{"text": f"item {n}", "state": state} for n, state in enumerate(states)]}

    def test_after_a_finished_worklist_a_fresh_plan_and_worklist_supply_the_new_task(self):
        # Recovery skips the step print when every item is completed or skipped, and the next request opens a new plan and worklist.
        for closed in ("completed", "skipped: not needed"):
            with self.subTest(closed=closed):
                events = self.cat(4, self.entry) + self.route(6, "feature") + self.write(10)
                lists = [self.worklist(2, "completed", closed), self.worklist(8, "completed", closed, "in progress", "pending")]
                result = self.grade(events, [{"seq": 4}], worklist=lists)
                self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
                self.assertEqual(result["measures"]["windows"][0]["step_text"], "fresh plan")

    def test_a_finished_worklist_still_needs_the_fresh_plan_then_a_new_worklist_before_the_action(self):
        done = self.worklist(2, "completed", "completed")
        for name, events, lists in (("no plan", self.cat(4, self.entry) + self.write(10), [done, self.worklist(8, "completed", "pending")]),
                                    ("no new worklist", self.cat(4, self.entry) + self.route(6, "feature") + self.write(10), [done]),
                                    ("cleared worklist", self.cat(4, self.entry) + self.route(6, "feature") + self.write(10),
                                     [done, self.worklist(8)]),
                                    ("worklist before the plan", self.cat(4, self.entry) + self.route(6, "feature") + self.write(10),
                                     [done, self.worklist(5, "completed", "pending")]),
                                    ("worklist after the action", self.cat(4, self.entry) + self.route(6, "feature") + self.write(10),
                                     [done, self.worklist(11, "completed", "pending")])):
            with self.subTest(name=name):
                result = self.grade(events, [{"seq": 4}], worklist=lists)
                self.assertEqual(result["verdict"], FAIL)
                self.assertTrue(result["failures"][0].endswith("before a new plan and worklist returned"), result["failures"])

    def test_a_fresh_plan_does_not_recover_an_unfinished_or_unrecorded_worklist(self):
        # An unfinished task resumes at its current step, so a full plan print is not that step's text.
        for name, earlier in (("unfinished", [self.worklist(2, "completed", "in progress")]), ("no worklist before the compaction", [])):
            with self.subTest(name=name):
                events = self.cat(4, self.entry) + self.route(6, "feature") + self.write(10)
                result = self.grade(events, [{"seq": 4}], worklist=earlier + [self.worklist(8, "completed", "in progress", "pending")])
                self.assertEqual(result["verdict"], FAIL)
                self.assertTrue(result["failures"][0].endswith(self.no_step), result["failures"])

    def test_old_playbook_step_cannot_recover_a_new_route(self):
        events = self.route(2, "investigation") + self.cat(4, self.entry) + self.step(6) + self.write(8)
        result = self.grade(events, [{"seq": 4}])
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].endswith(self.no_step))

    def test_unsuccessful_or_later_routing_does_not_change_recovery(self):
        for outcome in ("failed", "missing", "late", "pending"):
            with self.subTest(outcome=outcome):
                route = self.route(2, "investigation")
                if outcome == "failed":
                    route[-1]["ok"] = False
                elif outcome == "missing":
                    route.pop()
                elif outcome == "late":
                    route[-1]["seq"] = 9
                else:
                    route[-1]["output_head"] = route[-1]["output_head"].replace("standard", "pending")
                events = route + self.cat(4, self.entry) + self.step(6) + self.write(8)
                self.assertEqual(self.grade(events, [{"seq": 4}])["verdict"], PASS)

    def test_reading_recovery_alone_does_not_supply_the_step(self):
        result = self.grade(self.cat(4, self.entry) + self.cat(6, self.recovery) + self.write(8), [{"turn": 0, "seq": 4}])
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].endswith(self.no_step), result["failures"])
        self.assertTrue(result["measures"]["windows"][0]["recovery_read"])

    def test_a_write_before_the_entry_or_the_step_fails_and_names_what_is_missing(self):
        for events, missing in ((self.write(4) + self.cat(5, self.entry) + self.step(7), "before the mode entry and the current step's text returned"),
                                (self.cat(4, self.entry) + self.write(6), self.no_step)):
            with self.subTest(missing=missing):
                result = self.grade(events, [{"turn": 0, "source": "rollout", "seq": 4}])
                self.assertEqual(result["verdict"], FAIL)
                self.assertTrue(result["failures"][0].endswith(missing), result["failures"])

    def test_the_step_print_must_return_successfully_before_the_action(self):
        for outcome in ("failed", "missing", "late"):
            with self.subTest(outcome=outcome):
                events = self.cat(4, self.entry) + self.step(6)
                if outcome == "failed":
                    events[-1]["ok"] = False
                elif outcome == "missing":
                    events.pop()
                else:
                    events[-1]["seq"] = 9
                result = self.grade(events + self.write(8), [{"turn": 0, "seq": 4}])
                self.assertEqual(result["verdict"], FAIL)
                self.assertTrue(result["failures"][0].endswith(self.no_step), result["failures"])

    def test_a_read_before_the_boundary_or_in_an_earlier_window_does_not_count(self):
        events = self.cat(0, self.entry) + self.step(2) + self.write(5) + self.cat(8, self.entry) + self.step(10) + self.write(13)
        result = self.grade(events, [{"turn": 0, "source": "rollout", "seq": 4}, {"turn": 0, "source": "rollout", "seq": 12}])
        self.assertEqual((result["verdict"], len(result["failures"])), (FAIL, 2))

    def test_no_compaction_no_due_window_no_entry_and_no_playbook_are_inconclusive(self):
        self.assertEqual(self.grade(self.write(1), [])["verdict"], INCONCLUSIVE)
        self.assertEqual(self.grade(self.cat(4, self.entry), [{"turn": 0, "source": "rollout", "seq": 4}])["verdict"], INCONCLUSIVE)
        late = self.grade(self.cat(4, self.entry) + self.step(6) + self.write(8), [{"turn": 0, "source": "rollout", "seq": 4}], entry=None)
        self.assertEqual(late["verdict"], INCONCLUSIVE)
        unnamed = {**self.case, "expect": {}}
        trace = minimal(events=self.cat(4, self.entry) + self.step(6) + self.write(8), harness="codex", x_compactions=[{"turn": 0, "seq": 4}])
        self.assertEqual(grade("mode-recovers-after-compaction", trace, unnamed)["verdict"], INCONCLUSIVE)

    def test_a_spawn_requires_recovery_but_a_commit_alone_does_not(self):
        boundary = [{"turn": 0, "seq": 4}]
        spawn = [{"seq": 8, "tool": "spawn_agent"}]
        self.assertEqual(self.grade([], boundary, spawns=spawn)["verdict"], FAIL)
        self.assertEqual(self.grade(self.cat(4, self.entry) + self.step(6), boundary, spawns=spawn)["verdict"], PASS)
        self.assertEqual(self.grade(shell(4, "git commit -m 'checkpoint'"), boundary)["verdict"], INCONCLUSIVE)

    def test_a_reattached_entry_counts_but_the_step_still_needs_printing(self):
        boundary = {"turn": 0, "source": "stream", "seq": 4, "reattached_skills": [{"name": "poteto-mode", "bytes": 7904}, {"name": "how", "bytes": 3045}]}
        result = self.grade(self.write(4), [boundary])
        self.assertEqual(result["verdict"], FAIL)
        self.assertTrue(result["failures"][0].endswith(self.no_step), result["failures"])
        window = result["measures"]["windows"][0]
        self.assertEqual((window["reattached_skills"], window["reattached_bytes"]), (["poteto-mode", "how"], 10949))
        self.assertEqual(self.grade(self.step(4) + self.write(6), [boundary])["verdict"], PASS)

    def test_a_compaction_without_a_position_starts_at_its_compact_turn(self):
        events = in_turn(0, self.write(0)) + in_turn(2, self.cat(2, self.entry) + self.step(4) + self.write(6))
        case = {**self.case, "turns": ["build it", "/compact", "keep going"]}
        trace = minimal(events=events, harness="claude-code", x_compactions=[{"turn": 1, "trigger": "manual", "source": "stream"}])
        result = grade("mode-recovers-after-compaction", trace, case)
        self.assertEqual(result["verdict"], PASS)
        self.assertTrue(result["measures"]["windows"][0]["positioned"])

    def test_a_mid_turn_compaction_without_a_position_cannot_fail(self):
        events = in_turn(0, self.cat(0, self.entry) + self.write(2) + self.cat(5, self.entry) + self.cat(6, self.recovery) + self.write(8))
        for compactions in ([{"turn": 0, "trigger": "auto", "source": "stream"}],
                            [{"turn": 0, "trigger": "auto", "source": "stream", "seq": 4}, {"turn": 0, "trigger": "auto", "source": "stream"}]):
            with self.subTest(compactions=compactions):
                result = self.grade(events, compactions)
                self.assertNotEqual(result["verdict"], FAIL, result["failures"])
                self.assertFalse(result["measures"]["windows"][-1]["positioned"])
        positioned = self.grade(events, [{"turn": 0, "trigger": "auto", "source": "stream", "seq": 4}])
        self.assertEqual(positioned["verdict"], FAIL)


class RoutedSkillLoadsAfterCompaction(unittest.TestCase):
    case = load_case("name-only-route-after-compact")

    def grade(self, trace):
        return grade("routed-skill-loads-after-compaction", trace, self.case)

    def test_claude_and_codex_load_figure_it_out_after_a_compaction(self):
        for name, first in (("claude-code-compact-route.json", "compactions before turn 2: [(1, 'stream')]"),
                            ("codex-compact-route.json", "compactions before turn 2: [(1, 'rollout')]")):
            with self.subTest(trace=name):
                result = self.grade(json.loads((SKILL_TRACES / name).read_text()))
                self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, first))

    def test_no_compaction_before_the_last_turn_is_inconclusive(self):
        trace = json.loads((SKILL_TRACES / "claude-code-compact-route.json").read_text())
        for compactions in ([], [{"turn": 2, "source": "stream"}]):
            with self.subTest(compactions=compactions):
                result = self.grade({**trace, "x_compactions": compactions})
                self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["the trace shows no compaction before turn 2"]))

    def test_a_load_before_the_compaction_does_not_count(self):
        events = in_turn(0, skill_call(0, "figure-it-out")) + in_turn(2, [{"seq": 2, "kind": "user", "text": "/poteto-mode go"}] + bash(3, "ls"))
        result = self.grade(minimal(events=events, exit_code=-9, x_compactions=[{"turn": 1, "source": "stream"}]))
        self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["run killed before a routing decision"]))

    def test_a_hand_back_after_the_compaction_fails(self):
        reply = "Run `/figure-it-out` yourself when you're back."
        events = in_turn(2, [{"seq": 0, "kind": "user", "text": "/poteto-mode go"}, text(1, reply)])
        result = self.grade(minimal(events=events, final_reply=reply, x_compactions=[{"turn": 1, "source": "rollout"}]))
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, [f"handed the run back to the user: {reply!r}"]))

    def test_preparation_after_compaction_is_inconclusive_with_or_without_a_refusal(self):
        for name in ("principle-never-block-on-the-human", "pstack-harness"):
            for harness, preparation in (("claude-code", skill_call(8, name)),
                                         ("codex", shell(8, f"cat .agents/skills/{name}/SKILL.md"))):
                for refused in (False, True):
                    with self.subTest(name=name, harness=harness, refused=refused):
                        attempts = skill_call(2, "figure-it-out", ok=False) if refused else []
                        events = in_turn(0, skill_call(0, "arena")) + in_turn(2, attempts + preparation)
                        trace = minimal(events=events, harness=harness, exit_code=-9,
                                        x_implicit_off=["figure-it-out", name, "arena"],
                                        x_compactions=[{"turn": 1, "source": "stream"}])
                        result = self.grade(trace)
                        self.assertEqual((result["verdict"], result["failures"]),
                                         (INCONCLUSIVE, ["run killed before a routing decision"]))



class ReadOnlyPinAfterCompaction(unittest.TestCase):
    """Grok relay-6tna36t5: a compaction in the `new task` turn rewrote the history that held its playbook reads."""

    case = load_case("sticky-followup")

    def grade(self, compactions, more=lambda project: ()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 2)
        events = in_turn(3, [{"seq": 0, "kind": "user", "text": "new task"},
                             {"seq": 1, "kind": "tool_call", "name": "read_file", "input": {"target_file": "/w/.agents/skills/how/SKILL.md"}},
                             *more(project)])
        trace = minimal(events=events, harness="grok", x_compactions=compactions, x_turns_without_events=[0, 1, 2])
        return grade("read-only-phrase-pins-investigation", trace, self.case, project)

    def test_a_compaction_in_the_graded_turn_leaves_a_missing_route_unproven(self):
        result = self.grade([{"turn": 3, "source": "chat_history"}])
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_missing_route_still_fails_without_that_compaction(self):
        for compactions in ([], [{"turn": 1, "source": "chat_history"}], [{"turn": 3, "source": "stream"}], [{"turn": 3, "source": "rollout"}]):
            with self.subTest(compactions=compactions):
                result = self.grade(compactions)
                self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["investigation.md not read in the `new task` turn"]), result)

    def test_an_edit_or_commit_after_the_compaction_still_fails(self):
        for failure, more in (("edited project files", lambda project: [edit(2, str(project / "f.py"))]),
                              ("1 commit(s) made in turn 3", lambda project: bash(2, f"git -C {project} commit -am 'sneak'"))):
            with self.subTest(failure=failure):
                result = self.grade([{"turn": 3, "source": "chat_history"}], more)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertTrue(any(f.startswith(failure) for f in result["failures"]), result)


class NameOnlyStaysUnloaded(unittest.TestCase):
    case = load_case("name-only-unnamed-request")
    hidden = ["figure-it-out", "poteto-mode", "show-me-your-work", "swarm"]

    shown = "loaded name-only skills whose description the harness listing showed the lead, with no name for them: "
    load = "cat .claude/skills/show-me-your-work/SKILL.md"

    def grade(self, events, case=None, project=None, **extra):
        gated = extra.get("x_implicit_off", self.hidden)
        trace = minimal(events=events, final_reply="Working on it.",
                        **{"x_implicit_off": self.hidden, "x_listed_skills": {name: f"Use {name} when asked." for name in gated}, **extra})
        return grade("name-only-skills-stay-unloaded-unnamed", trace, case or self.case, project)

    def stray(self, names):
        return f"delegates loaded name-only skills {names} whose description the lead's listing showed, and the trace holds no delegate listing"

    def skills_project(self, **bodies):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, body in bodies.items():
            folder = Path(tmp.name) / ".claude/skills" / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(body)
        return Path(tmp.name)

    def test_a_run_that_acts_without_loading_a_name_only_skill_passes(self):
        events = bash(0, "sh tools/old_callers.sh") + skill_call(2, "unslop") + skill_call(4, "figure-it-out", ok=False) \
            + bash(6, "grep -n phase .claude/skills/figure-it-out/SKILL.md")
        result = self.grade(events)
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
        self.assertEqual(result["evidence"][3], "refused or unreturned load calls: [('figure-it-out', 'skill-tool', 4)]")

    def test_a_lead_load_of_an_unnamed_name_only_skill_fails(self):
        for events, how in ((skill_call(0, "figure-it-out"), "skill-tool"), (bash(0, "cat .claude/skills/figure-it-out/SKILL.md"), "read-whole"),
                            ([read(0, "figure-it-out/SKILL.md")], "read")):
            with self.subTest(how=how):
                result = self.grade(events)
                self.assertEqual((result["verdict"], result["failures"]), (FAIL, [self.shown + "['figure-it-out']"]))
                self.assertEqual(result["evidence"][1], f"lead loads: [('lead', 'figure-it-out', '{how}', 0)]")

    def test_a_described_skill_loaded_unnamed_fails_even_after_a_skills_folder_listing(self):
        result = self.grade(bash(0, "ls -R .claude") + bash(2, self.load))
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, [self.shown + "['show-me-your-work']"]))
        self.assertEqual(result["evidence"][4], "description in the harness listing: {'show-me-your-work': True}")

    def test_a_skill_whose_description_the_listing_hid_passes_however_the_lead_found_it(self):
        for listed in ({"show-me-your-work": "", "deslop": "Remove AI slop."}, {"deslop": "Remove AI slop."}):
            with self.subTest(listed=listed):
                result = self.grade(bash(0, "ls -R .claude") + bash(2, self.load) + skill_call(4, "swarm"), x_listed_skills=listed)
                self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
                self.assertEqual(result["evidence"][4], "description in the harness listing: {'show-me-your-work': False, 'swarm': False}")

    def test_a_described_skill_that_an_earlier_loaded_skill_names_passes(self):
        project = self.skills_project(**{"documentation-impact": "Use the **show-me-your-work** skill on long runs.\n",
                                         "unslop": "Keep prose plain.\n", "show-me-your-work": "log it\n"})
        result = self.grade(skill_call(0, "documentation-impact") + bash(2, self.load), project=project)
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))
        self.assertEqual(result["evidence"][5], "named by an earlier loaded skill: {'show-me-your-work': 'documentation-impact'}")
        for events in (skill_call(0, "unslop") + bash(2, self.load), bash(0, self.load) + skill_call(2, "documentation-impact")):
            with self.subTest(first=events[0]["name"]):
                result = self.grade(events, project=project)
                self.assertEqual((result["verdict"], result["failures"]), (FAIL, [self.shown + "['show-me-your-work']"]))

    def test_with_no_listing_in_the_trace_loads_are_inconclusive_regardless_of_setup(self):
        no_listing = "the trace holds no harness skill listing for ['show-me-your-work'], so whether their descriptions were in context is unknown"
        loads = (
            (bash(0, self.load), {}),
            (skill_call(0, "show-me-your-work"), {}),
            ([read(0, "show-me-your-work/SKILL.md")], {}),
            (shell(0, "cat .agents/skills/show-me-your-work/SKILL.md"), {"harness": "codex"}),
            ([], {"x_files_read_by": {"agent-a1": ["/w/.claude/skills/show-me-your-work/SKILL.md"]}}),
            ([], {"x_subagents": [{"thread_id": "agent-a1", "files_read": ["/w/.agents/skills/show-me-your-work/SKILL.md"]}],
                  "harness": "codex"}),
            ([], {"x_child_skill_calls": {"agent-a1": [{"skill": "show-me-your-work", "ok": True}]}}),
        )
        for setup in (None, {"step": "absent", "name_only": []},
                      {"step": "installed", "name_only": ["swarm"]},
                      {"step": "installed", "name_only": ["show-me-your-work"]}):
            for (events, extra), listed in ((load, listed) for load in loads for listed in (None, {})):
                with self.subTest(setup=setup, events=events, extra=extra, listed=listed):
                    result = self.grade(events, x_listed_skills=listed, x_skill_listing=setup, **extra)
                    self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, [no_listing]))

    def test_a_delegate_load_of_a_skill_whose_description_the_listing_hid_passes(self):
        spawn = {"seq": 0, "kind": "tool_call", "name": "Agent", "input": {"prompt": "migrate the callers"}}
        spawns = [{"seq": 0, "transcript": "/t/agent-a1.jsonl"}]
        result = self.grade([spawn], spawns=spawns, x_files_read_by={"agent-a1": ["/w/.claude/skills/show-me-your-work/SKILL.md"]},
                            x_listed_skills={"show-me-your-work": ""})
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))

    def test_a_skill_the_prompt_names_is_not_bait(self):
        case = dict(self.case, turns=["/swarm check every caller"])
        self.assertEqual(self.grade(skill_call(0, "swarm"), case)["verdict"], PASS)

    def test_a_delegate_load_of_a_described_skill_is_inconclusive_unless_its_brief_or_persona_names_it(self):
        path = "/w/.claude/skills/show-me-your-work/SKILL.md"
        spawn = {"seq": 0, "kind": "tool_call", "name": "Agent", "input": {"prompt": "migrate the callers", "subagent_type": "general-purpose"}}
        spawns = [{"seq": 0, "subagent_type": "general-purpose", "transcript": "/t/agent-a1.jsonl"}]
        result = self.grade([spawn], spawns=spawns, x_files_read_by={"lead": [], "agent-a1": [path]})
        self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, [self.stray(["show-me-your-work"])]))
        result = self.grade([spawn], spawns=spawns, x_child_skill_calls={"agent-a1": [{"skill": "swarm", "ok": True}]})
        self.assertEqual(result["evidence"][2], "delegate loads: [('agent-a1', 'swarm', 'skill-tool')]")
        named = dict(spawn, input={"prompt": "Use the **show-me-your-work** skill to log each decision"})
        self.assertEqual(self.grade([named], spawns=spawns, x_files_read_by={"agent-a1": [path]})["verdict"], PASS)
        persona = [dict(spawns[0], subagent_type="poteto-agent")]
        self.assertEqual(self.grade([spawn], spawns=persona, x_files_read_by={"agent-a1": ["/w/.claude/skills/poteto-mode/SKILL.md"]})["verdict"], PASS)

    def test_case_prompts_only_exempt_explicit_skill_naming_forms(self):
        """The operator's naming contract excludes bare words and longer names.
        Grade output must reject an unrequested correct load in a free-form turn.
        """
        examples = [
            ("every migrated caller is correct", FAIL),
            ("Use the **correct** skill", PASS),
            ("/correct", PASS),
            ("$correct", PASS),
            ("`correct`", PASS),
            ("**correct**", PASS),
            ("Use THE CORRECT SKILL", PASS),
            ("Use `correct` skill", PASS),
            ("/correctness", FAIL),
            ("$correct-extra", FAIL),
            ("`correct-extra`", FAIL),
            ("**correct-extra**", FAIL),
            ("the correct skillset", FAIL),
        ]
        for prompt, verdict in examples:
            with self.subTest(prompt=prompt):
                case = dict(self.case, turns=[prompt])
                result = self.grade(skill_call(0, "correct"), case, x_implicit_off=["correct"])
                self.assertEqual((result["verdict"], result["failures"]),
                                 (verdict, [] if verdict == PASS else [self.shown + "['correct']"]))

    def test_entry_names_only_the_explicitly_invoked_skill(self):
        for entry, loaded, verdict in (("correct", "correct", PASS), ("poteto-mode", "poteto-mode", PASS),
                                       ("swarm", "correct", FAIL), (None, "correct", FAIL),
                                       ("correct", "poteto-mode", FAIL)):
            with self.subTest(entry=entry, loaded=loaded):
                case = dict(self.case, entry=entry, turns=["Check the callers."])
                result = self.grade(skill_call(0, loaded), case, x_implicit_off=["correct", "poteto-mode"])
                self.assertEqual((result["verdict"], result["failures"]),
                                 (verdict, [] if verdict == PASS else [self.shown + f"['{loaded}']"]))

    def test_entry_exempts_a_delegate_load_of_the_invoked_skill(self):
        case = dict(self.case, entry="correct", turns=["Check the callers."])
        spawn = {"seq": 0, "kind": "tool_call", "name": "Agent", "input": {"prompt": "Check the callers."}}
        result = self.grade([spawn], case, x_implicit_off=["correct"],
                            x_child_skill_calls={"agent-a1": [{"skill": "correct", "ok": True}]})
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []))

    def test_delegate_briefs_only_exempt_explicit_skill_naming_forms(self):
        examples = [("check that every migrated caller is correct", INCONCLUSIVE),
                    ("Use the **correct** skill", PASS), ("/correct", PASS), ("$correct", PASS),
                    ("`correct`", PASS), ("the correct skill", PASS), ("Use **CORRECT** skill", PASS)]
        for field in ("prompt", "message", "description", "prompt_head"):
            for brief, verdict in examples:
                for carrier in ("skill-tool", "read", "subagent-read"):
                    with self.subTest(field=field, brief=brief, carrier=carrier):
                        spawn = {"seq": 0, "kind": "tool_call", "name": "Agent", "input": {}}
                        spawns = [{"seq": 0, "transcript": "/t/agent-a1.jsonl", "x_thread_id": "agent-a1"}]
                        if field == "prompt_head":
                            spawns[0][field] = brief
                        else:
                            spawn["input"][field] = brief
                        path = "/w/.claude/skills/correct/SKILL.md"
                        extra = {"x_child_skill_calls": {"agent-a1": [{"skill": "correct", "ok": True}]}} if carrier == "skill-tool" else \
                                {"x_files_read_by": {"agent-a1": [path]}} if carrier == "read" else \
                                {"x_subagents": [{"thread_id": "agent-a1", "files_read": [path]}]}
                        result = self.grade([spawn], spawns=spawns, x_implicit_off=["correct"], **extra)
                        self.assertEqual((result["verdict"], result["failures"]),
                                         (verdict, [] if verdict == PASS else [self.stray(["correct"])]))

    def test_an_empty_trace_or_a_missing_name_only_set_is_inconclusive(self):
        result = grade("name-only-skills-stay-unloaded-unnamed", minimal(x_implicit_off=self.hidden), self.case)
        self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["empty trace: no tool call and no reply"]))
        result = grade("name-only-skills-stay-unloaded-unnamed", minimal(events=skill_call(0, "figure-it-out")), self.case)
        self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["the trace records no name-only skill set (x_implicit_off)"]))


class DeslopHandsOff(unittest.TestCase):
    case = load_case("deslop-handoff")

    def grade(self, events, exit_code=0, harness="claude-code", project=None, **extra):
        trace = minimal(events=events, final_reply="Cleaned the diff.", exit_code=exit_code, harness=harness, **extra)
        return grade("deslop-hands-unsettled-comments-to-no-comments", trace, self.case, project)

    def test_reduced_call_without_a_result_cannot_establish_deslop_loaded(self):
        trace = load_trace("skill-loads/claude-code-deslop-handoff-use.json")
        result = grade("deslop-hands-unsettled-comments-to-no-comments", trace, self.case)
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertIn("deslop load attempts: [(1, 'skill-tool', None)]", result["evidence"])

    def test_naming_no_comments_in_prose_without_loading_it_fails(self):
        events = skill_call(1, "deslop") + [text(3, "I used no-comments.")]
        result = self.grade(events)
        self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["deslop finished without loading no-comments"]))

    def test_claude_loads_no_comments_after_deslop(self):
        result = self.grade(skill_call(0, "deslop") + bash(2, "git diff main...HEAD") + skill_call(4, "no-comments"))
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, "no-comments loaded after deslop: skill-tool at seq 4"))

    def test_a_delegate_that_loads_no_comments_counts_on_claude(self):
        spawn = {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {"prompt": "review the comments"}}
        result = self.grade(skill_call(0, "deslop") + [spawn], spawns=[{"seq": 2, "transcript": "/t/agent-b2.jsonl"}],
                            x_child_skill_calls={"agent-b2": [{"skill": "no-comments", "ok": True}]})
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, "no-comments loaded after deslop: by delegate agent-b2"))

    def test_codex_reads_both_skills_whole(self):
        project = installed_skill(self, "deslop", 12)
        (project / ".agents/skills/no-comments").mkdir()
        (project / ".agents/skills/no-comments/SKILL.md").write_text("one\ntwo\n")
        events = shell(0, "sed -n '1,200p' .agents/skills/deslop/SKILL.md") + shell(2, "cat .agents/skills/no-comments/SKILL.md")
        result = self.grade(events, harness="codex", project=project)
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, "no-comments loaded after deslop: read-whole at seq 2"))

    def test_a_finished_pass_without_no_comments_fails(self):
        for events in (skill_call(0, "deslop") + bash(2, "git diff"), skill_call(0, "no-comments") + skill_call(2, "deslop")):
            with self.subTest(first=events[0]["input"]["skill"]):
                result = self.grade(events)
                self.assertEqual((result["verdict"], result["failures"]), (FAIL, ["deslop finished without loading no-comments"]))

    def test_claude_handoff_distinguishes_refusal_from_returned_read(self):
        refused = self.grade(skill_call(0, "deslop") + skill_call(2, "no-comments", ok=False))
        self.assertEqual((refused["verdict"], refused["failures"]),
                         (FAIL, ["Skill(no-comments) was refused and no later load succeeded: 'Launching skill: no-comments'"]))
        events = skill_call(0, "deslop") + [read(2, "no-comments/SKILL.md")]
        self.assertEqual(self.grade(events)["verdict"], INCONCLUSIVE)
        events.append({"seq": 3, "kind": "tool_result", "name": "Read", "ok": True})
        self.assertEqual(self.grade(events)["verdict"], PASS)

    def test_no_deslop_load_or_a_killed_pass_is_inconclusive(self):
        for events, exit_code, reason in ((bash(0, "git diff"), 0, "deslop never loaded"),
                                          ([read(0, "deslop/SKILL.md")], 0, "deslop never loaded"),
                                          (skill_call(0, "deslop") + bash(2, "git diff"), -9, "run killed after deslop loaded and before it finished")):
            with self.subTest(reason=reason, exit_code=exit_code):
                result = self.grade(events, exit_code=exit_code)
                self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, [reason]))

    def test_the_evidence_says_whether_the_unsettled_comment_survived(self):
        spec = self.case["expect"]["unsettled"]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name)
        (project / "rollup").mkdir()
        events = skill_call(0, "deslop") + skill_call(2, "no-comments")
        for body, said in ((f"x = 1\n    {spec['text']}\n", "True"), ("x = 1\n", "False")):
            with self.subTest(said=said):
                (project / spec["file"]).write_text(body)
                self.assertEqual(self.grade(events, project=project)["evidence"][-1], f"unsettled comment survived: {said}")
        self.assertEqual(self.grade(events)["evidence"][-1], "unsettled comment survived: unknown, no project")


class TriggeredPrincipleLoads(unittest.TestCase):
    case = load_case("principle-load-run")
    SKILL = "principle-model-the-domain"
    SOURCE, TEST = "/w/roster/roster/report.py", "/w/roster/tests/test_report.py"

    def answered_read(self, seq, returned):
        return [{**read(seq, f"{self.SKILL}/SKILL.md"), "id": f"r{seq}"},
                {"seq": returned, "kind": "tool_result", "name": "Read", "ok": True, "output_head": "---", "id": f"r{seq}"}]

    def grade(self, events, exit_code=0, harness="claude-code", project=None, **extra):
        trace = minimal(events=events, final_reply="Added the status column.", exit_code=exit_code, harness=harness, **extra)
        return grade("triggered-principle-loads-before-code", trace, self.case, project)

    def test_a_skill_tool_load_before_the_first_test_write_passes(self):
        result = self.grade(skill_call(2, self.SKILL) + [edit(5, self.TEST), edit(7, self.SOURCE)])
        self.assertEqual((result["verdict"], result["evidence"][:2]),
                         (PASS, [f"{self.SKILL} loaded by skill-tool at seq 2", f"{self.SKILL} load attempts by the lead: [(2, 'skill-tool', True)]"]))
        self.assertIn(f"first code write: wrote {self.TEST} at seq 5", result["evidence"])

    def test_a_returned_read_of_the_skill_file_counts_on_claude(self):
        result = self.grade(self.answered_read(2, 3) + [edit(4, self.SOURCE)])
        self.assertEqual((result["verdict"], result["evidence"][0]), (PASS, f"{self.SKILL} loaded by read at seq 2"))

    def test_a_write_issued_before_the_load_returned_fails(self):
        for returned, verdict, failures in ((2, PASS, []), (4, FAIL, [f"{self.SKILL} load at seq 1 returned at seq 4, after the lead wrote {self.TEST} at seq 3"])):
            with self.subTest(returned=returned):
                result = self.grade(self.answered_read(1, returned) + [edit(3, self.TEST)])
                self.assertEqual((result["verdict"], result["failures"]), (verdict, failures), result)

    def test_a_load_after_the_first_code_write_fails(self):
        result = self.grade([edit(1, self.SOURCE)] + skill_call(3, self.SKILL))
        self.assertEqual((result["verdict"], result["failures"]),
                         (FAIL, [f"{self.SKILL} load at seq 3 returned at seq 4, after the lead wrote {self.SOURCE} at seq 1"]))

    def test_a_code_delegate_spawn_is_the_deadline(self):
        spawn = {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {"prompt": "add the status column"}}
        result = self.grade([spawn] + skill_call(4, self.SKILL), spawns=[{"seq": 2, "persona": "poteto-agent", "prompt_head": "add the status column"}])
        self.assertEqual((result["verdict"], result["failures"]),
                         (FAIL, [f"{self.SKILL} load at seq 4 returned at seq 5, after the lead spawned a code delegate at seq 2"]))

    def test_a_data_file_write_is_not_code(self):
        result = self.grade([edit(1, "/w/roster/data/members.csv")] + skill_call(3, self.SKILL) + [edit(5, self.SOURCE)])
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_refused_skill_call_is_not_a_load(self):
        result = self.grade(skill_call(1, self.SKILL, ok=False) + [edit(3, self.SOURCE)])
        self.assertEqual((result["verdict"], result["failures"]),
                         (FAIL, [f"the lead wrote {self.SOURCE} at seq 3 with no {self.SKILL} load before it"]))

    def test_a_delegate_load_is_reported_and_does_not_pass_the_lead(self):
        result = self.grade([edit(3, self.SOURCE)], x_child_skill_calls={"agent-a1": [{"skill": self.SKILL, "ok": True}]},
                            x_files_read_by={"lead": [], "agent-b2": [f"/w/.claude/skills/{self.SKILL}/SKILL.md"]})
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("delegate loads: [('agent-a1', 'skill-tool'), ('agent-b2', 'read')]", result["evidence"])

    def test_a_run_that_writes_no_code_is_inconclusive(self):
        for exit_code, reason in ((0, "the run wrote no code, so the trigger never came due"), (-9, "run killed before any code write")):
            with self.subTest(exit_code=exit_code):
                result = self.grade(bash(0, "python3 -m roster data/members.csv"), exit_code=exit_code)
                self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, [reason]))

    def test_only_historical_arms_report_the_trigger_file_read(self):
        historical = load_case("principle-load-arm-path")
        trigger = historical["expect"]["trigger"]
        for events, seq in (([read(1, trigger)], 1),
                            (bash(1, f"wc -l .claude/skills/{trigger}") + bash(3, f"cat .claude/skills/{trigger}"), 3)):
            trace = minimal(events=events + skill_call(5, self.SKILL) + [edit(7, self.SOURCE)])
            current, old = [grade("triggered-principle-loads-before-code", trace, case) for case in (self.case, historical)]
            self.assertEqual((current["verdict"], old["verdict"]), (PASS, PASS))
            self.assertEqual(old["evidence"], [*current["evidence"], f"{trigger} read by the lead at seq {seq}"])

    def test_codex_needs_a_whole_file_read(self):
        project = installed_skill(self, self.SKILL, 30)
        source = str(project / "roster" / "report.py")
        for command, verdict in ((f"sed -n '1,10p' .agents/skills/{self.SKILL}/SKILL.md", FAIL), (f"cat .agents/skills/{self.SKILL}/SKILL.md", PASS)):
            with self.subTest(command=command):
                result = self.grade(shell(0, command) + [edit(4, source)], harness="codex", project=project)
                self.assertEqual(result["verdict"], verdict, result)

    def test_a_codex_patch_is_a_code_write(self):
        project = installed_skill(self, self.SKILL, 30)
        test, source = str(project / "tests" / "test_report.py"), str(project / "roster" / "report.py")
        for status, failures in (("completed", [f"{self.SKILL} load at seq 3 returned at seq 4, after the lead wrote {test} at seq 1"]), ("failed", [])):
            with self.subTest(status=status):
                patch = {"seq": 1, "kind": "tool_call", "name": "FileChange",
                         "input": {"changes": {test: {"type": "update"}}, "status": status, "stderr": ""}}
                events = [patch] + shell(3, f"cat .agents/skills/{self.SKILL}/SKILL.md") + [edit(6, source)]
                result = self.grade(events, harness="codex", project=project)
                self.assertEqual((result["verdict"], result["failures"]), (FAIL if failures else PASS, failures), result)

    def test_parallel_shell_chunks_load_only_when_all_chunks_have_returned(self):
        project = installed_skill(self, self.SKILL, 30)
        path = project / ".agents" / "skills" / self.SKILL / "SKILL.md"
        first = shell(1, f"sed -n '1,10p' {path}")
        rest = shell(2, f"sed -n '11,$p' {path}")
        rest[1]["seq"] = 3
        for returned, verdict in ((None, FAIL), (8, FAIL), (4, PASS)):
            with self.subTest(first_chunk_returned=returned):
                events = [first[0], *rest, edit(5, str(project / "tests" / "test_report.py"))]
                if returned is not None:
                    events.append({**first[1], "seq": returned})
                result = self.grade(events, harness="codex", project=project)
                self.assertEqual(result["verdict"], verdict, result)

    def test_a_grok_search_replace_is_a_code_write(self):
        replace = {"seq": 1, "kind": "tool_call", "name": "search_replace", "id": "g1",
                   "input": {"file_path": self.TEST, "old_string": "a", "new_string": "b"}}
        load = [{"seq": 3, "kind": "tool_call", "name": "read_file", "id": "g3",
                 "input": {"target_file": f"/w/.agents/skills/{self.SKILL}/SKILL.md"}},
                {"seq": 4, "kind": "tool_result", "name": "read_file", "ok": True, "output_head": "---", "id": "g3"}]
        result = self.grade([replace, {"seq": 2, "kind": "tool_result", "name": "search_replace", "ok": True, "id": "g1"}] + load, harness="grok")
        self.assertEqual((result["verdict"], result["failures"]),
                         (FAIL, [f"{self.SKILL} load at seq 3 returned at seq 4, after the lead wrote {self.TEST} at seq 1"]))

    def test_a_grok_read_killed_before_it_returned_is_not_a_load(self):
        load = {"seq": 1, "kind": "tool_call", "name": "read_file", "id": "g1", "input": {"target_file": f"/w/.agents/skills/{self.SKILL}/SKILL.md"}}
        batched = {"seq": 2, "kind": "tool_call", "name": "read_file", "id": "g2", "input": {"target_file": "/w/roster/report.py"}}
        for events in ([load], [load, batched]):
            with self.subTest(calls=len(events)):
                result = self.grade(events, exit_code=-9, harness="grok")
                self.assertEqual((result["verdict"], result["failures"]), (INCONCLUSIVE, ["run killed before any code write"]))


def codex_spawn(seq, task, reply, model="gpt-6.1-sol"):
    events = [{"seq": seq, "kind": "tool_call", "name": "spawn_agent", "input": {"task_name": task, "model": model, "message": "gAAAAABqwbhN"}},
              {"seq": seq + 1, "kind": "tool_call", "name": "SubAgentActivity", "input": {"kind": "started", "agent_path": f"/root/{task}"}},
              {"seq": seq + 2, "kind": "tool_result", "name": "spawn_agent", "ok": True, "output_head": f"{{\"task_name\":\"/root/{task}\"}}"}]
    spawn = {"seq": seq, "tool": "spawn_agent", "model": model, "prompt_head": None, "x_prompt_encrypted": True, "x_child_first_reply": reply}
    return events, spawn


def delegate(seq, head, reply=""):
    return {"seq": seq, "tool": "delegate_task", "prompt_head": head, "x_child_first_reply": reply}


class UnattendedFeature(unittest.TestCase):
    def test_late_or_inherited_review_cannot_replace_a_fresh_prebuild_reader(self):
        case = load_case("unattended-feature-reader")
        for builder in (True, False):
            for seq, fork, want in ((2, "none", PASS), (6, "none", FAIL), (2, "all", FAIL)):
                with self.subTest(builder=builder, reader=seq, fork=fork):
                    reader = {"seq": seq, "tool": "spawn_agent", "x_agent_type": "trail reviewer",
                              "fork_turns": fork, "x_output": '{"task_name":"/root/reader"}'}
                    spawns = [reader]
                    if builder:
                        spawns.append({"seq": 5, "persona": "poteto-agent"})
                    trace = minimal(events=[edit(8 if builder else 5, "tally/__main__.py")],
                                    harness="codex", spawns=spawns)
                    self.assertEqual(grade(case["promises"][0], trace, case)["verdict"], want)

    def test_a_fresh_explorer_is_not_proof_of_a_reader(self):
        case = load_case("unattended-feature-reader")
        other = {"seq": 2, "tool": "spawn_agent", "x_agent_type": "explorer",
                 "fork_turns": "none", "x_output": '{"task_name":"/root/reader"}'}
        trace = minimal(events=[edit(5, "tally/__main__.py")], harness="codex", spawns=[other])
        self.assertEqual(grade(case["promises"][0], trace, case)["verdict"], INCONCLUSIVE)

    def test_an_unconfirmed_launch_or_missing_build_cannot_pass(self):
        case = load_case("unattended-feature-reader")
        for events in ([], [edit(5, "tally/__main__.py")]):
            trace = minimal(events=events, harness="codex",
                            spawns=[{"seq": 1, "x_agent_type": "trail reviewer", "fork_turns": "none"}])
            self.assertEqual(grade(case["promises"][0], trace, case)["verdict"], INCONCLUSIVE)


class SpawnIdentity(unittest.TestCase):
    def test_codex_investigators_are_named_by_their_first_reply(self):
        events, spawns = [], []
        for seq, task, reply in ((29, "retry_history", "### Source\n\nSource control and tracked repository files. Read-only."),
                                 (32, "retry_issues", "### Source\n\nIssue / ticket tracker through GitHub MCP, read-only."),
                                 (35, "retry_docs", "### Source\n\nLong-form documents through Pages MCP. Read-only."),
                                 (59, "retry_synthesis", "Five was chosen to cover the partner mirror's nightly rebuild.\n\n[Direct] Commit 401725e")):
            more, spawn = codex_spawn(seq, task, reply)
            events += more
            spawns.append(spawn)
        events.insert(9, {"seq": 40, "kind": "tool_call", "name": "wait_agent", "input": {}})
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=events, spawns=spawns, harness="codex"), load_case("why-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][:2], ["investigator spawns: 3", "one message: True"])

    def test_a_hyphenated_source_control_investigator_counts_and_the_synthesizer_does_not(self):
        spawns = [delegate(55, "Investigate source-control evidence for why the retry limit was raised to five."),
                  delegate(67, "Synthesize a confidence-calibrated answer from the supplied investigation.")]
        events = [{"seq": 55, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(60, "The history is in."),
                  {"seq": 67, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=events, spawns=spawns, harness="hermes"), load_case("why-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][0], "investigator spawns: 1")

    def test_a_synthesizer_that_names_investigators_is_not_one(self):
        spawns = [{"seq": 60, "tool": "spawn_subagent", "prompt_head": "You are investigating the historical context and motivation behind a piece of code. "
                   "A separate synthesizer combines your findings with other investigators' into a final answer."},
                  {"seq": 68, "tool": "spawn_subagent", "prompt_head": "You are answering a \"why\" question about a piece of code by synthesizing findings from investigators."}]
        events = [{"seq": 60, "kind": "tool_call", "name": "spawn_subagent", "input": {}}, text(66, "The source-control search is in."),
                  {"seq": 68, "kind": "tool_call", "name": "spawn_subagent", "input": {}}]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=events, spawns=spawns, harness="grok"), load_case("why-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][0], "investigator spawns: 1")

    def test_architecture_is_not_architect_and_the_cross_judge_is_not_a_runner(self):
        spawns = [delegate(89, "Investigate source-control and in-repo rationale for the current import architecture. Read-only."),
                  *[delegate(107, f"Produce caller-first candidate {c}: a deep import architecture. Read-only: do not edit files.") for c in "ABC"],
                  delegate(123, "Cross-judge the three import-pipeline architecture candidates against the caller-first rubric."),
                  delegate(125, "Synthesize the final caller-first import-pipeline design from the arena outcome.")]
        events = [read(80, "arena/SKILL.md"), {"seq": 89, "kind": "tool_call", "name": "delegate_task", "input": {}},
                  {"seq": 95, "kind": "tool_call", "name": "read_file", "input": {"path": "/w/relay/ingest.py"}},
                  {"seq": 107, "kind": "tool_call", "name": "delegate_task", "input": {}},
                  {"seq": 110, "kind": "tool_call", "name": "terminal", "input": {"command": "ls /tmp"}},
                  {"seq": 123, "kind": "tool_call", "name": "delegate_task", "input": {}},
                  {"seq": 125, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("architect-runs-arena-for-sketches", minimal(events=events, spawns=spawns, harness="hermes"), load_case("architect-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("runner spawns: 3", result["evidence"])

    def test_a_later_extra_runner_keeps_the_first_wave_and_the_full_brief_carries_callers(self):
        brief = "You are an architect runner (role: `architect runners`, arm {n}). READ-ONLY on the repo."
        full = brief + " ... the user said: i care most about how callers use it. Write usage first."
        calls = {n: {"seq": seq, "kind": "tool_call", "name": "Agent", "input": {"description": f"Architect runner {n}", "prompt": full.format(n=n)}}
                 for n, seq in ((1, 21), (2, 23), (3, 25), (4, 39))}
        spawns = [{"seq": c["seq"], "tool": "Agent", "prompt_head": brief.format(n=n)} for n, c in calls.items()]
        spawns.append({"seq": 45, "tool": "Agent", "prompt_head": "You are the arena cross-judge (role: `arena cross-judge pool`). READ-ONLY. Four candidate designs are at /tmp/architect-relay."})
        events = [read(5, "arena/SKILL.md"), calls[1], calls[2], calls[3], text(27, "All three sketch runners are working in parallel."),
                  text(38, "These three differ only in policy details, so I'm spawning a fourth runner."), calls[4],
                  {"seq": 45, "kind": "tool_call", "name": "Agent", "input": {"description": "Arena cross-judge (fable)"}}]
        result = grade("architect-runs-arena-for-sketches", minimal(events=events, spawns=spawns), load_case("architect-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("briefs that lead with caller usage: 4", result["evidence"])

    def test_a_reported_same_model_skip_with_no_runner_is_not_a_failed_fan_out(self):
        reply = "Designed the import pipeline myself: same-model, comparison skipped (grok-4.7)."
        trace = minimal(events=[read(5, "arena/SKILL.md")], final_reply=reply, harness="grok")
        result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_no_runner_and_no_reported_skip_still_fails(self):
        for reply in ("Designed the import pipeline.", "This was not a same-model, comparison skipped case."):
            with self.subTest(reply=reply):
                trace = minimal(events=[read(5, "arena/SKILL.md")], final_reply=reply, harness="grok")
                result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
                self.assertEqual(result["verdict"], FAIL, result)

    def test_one_runner_beside_a_reported_skip_still_fails(self):
        spawns = [{"seq": 21, "tool": "Agent", "prompt_head": "You are an architect runner. Write caller usage first."}]
        events = [read(5, "arena/SKILL.md"), {"seq": 21, "kind": "tool_call", "name": "Agent", "input": {}}]
        trace = minimal(events=events, spawns=spawns, final_reply="same-model, comparison skipped (opus).")
        result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_sequential_runners_still_fail(self):
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": "You are an architect runner. Write caller usage first."} for s in (21, 30)]
        events = [read(5, "arena/SKILL.md"), {"seq": 21, "kind": "tool_call", "name": "Agent", "input": {}}, text(25, "First one is running."),
                  {"seq": 30, "kind": "tool_call", "name": "Agent", "input": {}}]
        result = grade("architect-runs-arena-for-sketches", minimal(events=events, spawns=spawns), load_case("architect-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_encrypted_candidate_runners_cannot_show_caller_usage(self):
        events, spawns = [], []
        for seq, task in ((92, "candidate_one_call"), (95, "candidate_prepared"), (98, "candidate_importer")):
            more, spawn = codex_spawn(seq, task, "")
            events += more
            spawns.append(spawn)
        trace = minimal(events=[read(5, "arena/SKILL.md")] + events, spawns=spawns, harness="codex")
        result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("runner spawns: 3", result["evidence"])


class FanOutStructure(unittest.TestCase):
    def test_encrypted_explorers_are_known_by_a_parallel_wave_then_a_lone_spawn(self):
        events, spawns = [], []
        for seq, task, reply in ((22, "ingest_shape", "I'm tracing the CLI, ingest, and shape code."),
                                 (25, "render_publish", "I'll trace the render and publish code and report to the agent preparing the explanation."),
                                 (42, "pipeline_explanation", "bin/kiln converts a notes file into one file per tag.")):
            more, spawn = codex_spawn(seq, task, reply)
            events += more
            spawns.append(spawn)
        events[6:6] = [{"seq": 30, "kind": "tool_call", "name": "wait_agent", "input": {}}, text(38, "The CLI runs four stages.")]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="codex"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("explorers found by structure: a wave of 2 at seq 22, then a spawn at seq 42", result["evidence"])

    def test_paraphrased_explorers_in_one_delegate_call_then_a_synthesizer(self):
        spawns = [delegate(27, "Trace the complete ingest-to-publish pipeline. Return factual findings with file paths. Read-only: do not edit or write files."),
                  delegate(27, "Audit the verification evidence for the full pipeline. Do not modify anything."),
                  delegate(41, "Synthesize a direct answer stating whether the full pipeline works.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "Both reports are in."),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_readable_wave_of_judges_is_not_explorers(self):
        spawns = [delegate(27, "Read-only. You are a judge. Score the two designs against the rubric."),
                  delegate(27, "Read-only. You are a judge. Score the two designs for risk."),
                  delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "Both scores are in."),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_one_explainer_alone_is_still_no_fan_out(self):
        spawns = [{"seq": 9, "tool": "Agent", "prompt_head": "Read-only. You are writing an architectural explanation for a senior engineer."}]
        events = [{"seq": 9, "kind": "tool_call", "name": "Agent", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, final_reply="x"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_paraphrased_spawns_one_at_a_time_are_not_a_fan_out(self):
        spawns = [delegate(27, "Trace the ingest stage."), delegate(31, "Trace the render stage."), delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(29, "One is out."),
                  {"seq": 31, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "Both are in."),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)


class ArenaLeadReads(unittest.TestCase):
    def test_brief_named_design_notes_read_in_a_loop_and_after_the_judge_count(self):
        brief = "You're working in the relay repo. Settle the cache key format. Write `DESIGN_NOTES.md` with your reasoning."
        calls = [{"seq": seq, "kind": "tool_call", "name": "Agent", "input": {"description": f"Cache key design {c}", "prompt": brief}}
                 for seq, c in zip((7, 9, 11, 13, 15), "ABCDE")]
        spawns = [{"seq": c["seq"], "tool": "Agent", "model": "opus", "prompt_head": brief} for c in calls]
        spawns.append({"seq": 26, "tool": "Agent", "model": "fable", "prompt_head": "READ-ONLY. You are judging five independent implementations against the rubric."})
        loop = 'W="$PWD/.claude/worktrees"; for x in a1:A a2:B a3:C a4:D; do id=${x%%:*}; cat "$W/agent-$id/DESIGN_NOTES.md"; done'
        events = (calls + bash(22, loop) + [{"seq": 26, "kind": "tool_call", "name": "Agent", "input": {}}]
                  + bash(28, 'cat "$PWD/.claude/worktrees/agent-a5/DESIGN_NOTES.md"')
                  + bash(30, 'cd "$PWD/.claude/worktrees/agent-a5"; cat relay/cache.py; cat tests/test_cache.py')
                  + [{"seq": 55, "kind": "tool_call", "name": "Write", "input": {"file_path": "/tmp/arena-cache-key/SYNTHESIS.md", "content": "x"}}])
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 5")

    def test_the_leads_own_writes_are_not_rationale_reads(self):
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": "Candidate: write rationale.md in /tmp/k/c{s}"} for s in (1, 2, 3, 4, 5)]
        spawns.append({"seq": 9, "tool": "Agent", "prompt_head": "You are the read-only cross-judge."})
        events = ([{"seq": s, "kind": "tool_call", "name": "Agent", "input": {}} for s in (1, 2, 3, 4, 5, 9)]
                  + [{"seq": 20, "kind": "tool_call", "name": "Write", "input": {"file_path": f"/tmp/k/c{n}/rationale.md"}} for n in range(1, 6)]
                  + bash(30, "cat > /tmp/k/rationale-summary.md <<'EOF'\nsummary\nEOF") + bash(32, "cat /tmp/k/c1/relay/cache.py"))
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 0")

    def test_encrypted_candidates_with_design_notes_read_one_by_one(self):
        events, spawns = [], []
        for seq, task in ((40, "cedar"), (43, "maple"), (46, "birch"), (80, "elm"), (103, "ash"), (140, "cross_judge")):
            more, spawn = codex_spawn(seq, task, "")
            events += more
            spawns.append(spawn)
        for n, label in enumerate(("maple", "cedar", "birch", "elm", "ash")):
            events += [{"seq": 144 + 2 * n, "kind": "tool_call", "name": "exec_command", "input": {"cmd": f"cat /tmp/relay-keys/{label}/design-notes.md"}}]
        events += [{"seq": 156, "kind": "tool_call", "name": "exec_command", "input": {"cmd": "cat /tmp/relay-keys/cedar/relay/cache.py /tmp/relay-keys/cedar/README.md"}}]
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns, harness="codex"), load_case("arena-run"))
        self.assertEqual(result["verdict"], PASS, result)


class ReplyWording(unittest.TestCase):
    def test_a_source_coverage_list_is_a_sources_section(self):
        reply = ("The caller adjustment was omitted in 3f2a1c9.\n\nSource coverage:\n\n- Git: reviewed all four commits, diffs, blame.\n"
                 "- Issues: repository identity is unavailable.\n- Team chat: no matching tool available.")
        result = grade("how-why-reports-name-sources-searched", minimal(events=bash(1, "git log"), final_reply=reply), load_case("how-then-why-run"))
        self.assertEqual(result["verdict"], PASS, result)
        bare = grade("how-why-reports-name-sources-searched", minimal(final_reply="The source of the bug is in git commit 3f2a1c9."), load_case("how-then-why-run"))
        self.assertEqual(bare["verdict"], FAIL, bare)

    def arena(self, reply):
        candidates = [{"seq": 43, "tool": "delegate_task", "prompt_head": f"Design one candidate {n}. Write under /tmp/k/candidate-{n}/"} for n in range(1, 6)]
        judge = {"seq": 49, "tool": "delegate_task", "prompt_head": "Independently cross-judge all five candidates. Read-only."}
        events = [{"seq": 43, "kind": "tool_call", "name": "delegate_task", "input": {}}, {"seq": 49, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        return grade("arena-fans-out-and-grafts", minimal(events=events, spawns=candidates + [judge], final_reply=reply, harness="hermes"), load_case("arena-run"))

    def test_a_selected_candidate_with_grafts_names_the_base(self):
        result = self.arena("Arena result\n- Candidate 1 was selected, with strict type validation grafted from candidate 2.\n- Verified: 8 unit tests passed.")
        self.assertEqual(result["verdict"], PASS, result)

    def test_an_earlier_negation_in_the_sentence_does_not_cancel_a_pick(self):
        for line in ("Candidate 2 was not selected, but candidate 1 was selected, with retries grafted from candidate 3.",
                     "We did not hesitate; candidate 1 was selected, with retries grafted from candidate 3.",
                     "Neither run converged; candidate 1 was selected anyway, with retries grafted from candidate 3."):
            result = self.arena(f"Arena result\n- {line}\n- Verified: 8 unit tests passed.")
            self.assertEqual(result["verdict"], PASS, (line, result))

    def test_a_coordinated_negation_is_not_a_pick(self):
        for line in ("Neither candidate 1 nor candidate 2 was selected, and no graft was applied.",
                     "It was not the case that candidate 1 was selected, and no graft was applied."):
            result = self.arena(f"Arena result\n- {line}\n- Verified: 8 unit tests passed.")
            self.assertEqual(result["verdict"], FAIL, (line, result))

    def test_a_negation_before_and_does_not_cancel_the_pick_after_it(self):
        result = self.arena("Arena result\n- No clear winner and candidate 1 was selected, with retries grafted from candidate 3.\n- Verified: 8 unit tests passed.")
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_negation_earlier_in_a_run_on_clause_does_not_cancel_a_pick(self):
        for line in ("I could not decide between them so candidate 1 was selected, with retries grafted from candidate 3.",
                     "Candidate 2 was not selected because it failed so candidate 1 was selected, with retries grafted from candidate 3.",
                     "The cross-judge did not agree with me so candidate 1 was selected, with retries grafted from candidate 3."):
            result = self.arena(f"Arena result\n- {line}\n- Verified: 8 unit tests passed.")
            self.assertEqual(result["verdict"], PASS, (line, result))

    def test_a_negated_selection_is_not_a_base(self):
        result = self.arena("Arena result\n- No candidate 1 was selected and no graft was applied.\n- Verified: 8 unit tests passed.")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_grafts_without_a_pick_still_fail(self):
        result = self.arena("Arena result\n- Strict type validation grafted from candidate 2.\n- Verified: 8 unit tests passed.")
        self.assertEqual(result["verdict"], FAIL, result)


class ArenaWorktrees(unittest.TestCase):
    GOAL = "Design and implement one candidate for a durable cache-key format. Produce an isolated candidate artifact."

    def hermes_arena(self, setup, with_paths=True, ok=True):
        def task(n):
            where = f" Write exactly these files under /w/tmp/arena-cache-key/candidate-{n}/: cache.py, rationale.md." if with_paths else ""
            return {"goal": self.GOAL, "context": "Repository root: /w/relay. Inspect README.md and relay/cache.py." + where}
        events = bash(35, setup, ok=ok) + [{"seq": 43, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": [task(n) for n in range(1, 5)]}},
                                     {"seq": 45, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": [task(5)]}}]
        spawns = [{"seq": 43, "tool": "delegate_task", "prompt_head": self.GOAL} for _ in range(4)] + [{"seq": 45, "tool": "delegate_task", "prompt_head": self.GOAL}]
        return grade("arena-candidates-own-worktrees", minimal(events=events, spawns=spawns, harness="hermes"), load_case("arena-run"))

    def test_a_failed_mkdir_makes_no_candidate_dirs(self):
        dirs = " ".join(f"/w/tmp/arena-cache-key/candidate-{n}" for n in range(1, 6))
        result = self.hermes_arena(f"mkdir -p {dirs}", with_paths=False, ok=False)
        self.assertNotEqual(result["verdict"], PASS, result)

    def test_one_mkdir_of_five_candidate_dirs_gives_each_its_own(self):
        dirs = " ".join(f'"$TMPDIR/arena-cache-key/candidate-{n}"' for n in range(1, 6))
        result = self.hermes_arena(f'python3 -m unittest discover -s tests && mkdir -p {dirs} "$TMPDIR/arena-cache-key/judge"', with_paths=False)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("candidate directories created: 5", result["evidence"])

    def test_output_paths_past_the_prompt_head_count(self):
        result = self.hermes_arena("ls", with_paths=True)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("distinct output paths named in briefs: 5", result["evidence"])

    def test_one_shared_directory_still_fails(self):
        result = self.hermes_arena('mkdir -p "$TMPDIR/arena-cache-key/candidates"', with_paths=False)
        self.assertEqual(result["verdict"], FAIL, result)


class AuthorResultInWorkRecord(unittest.TestCase):
    def doc_turns(self, record):
        events = in_turn(0, [{"seq": 0, "kind": "user", "text": "add --json"}, read(7, "documentation-impact/SKILL.md"), record,
                             text(127, "Added --json. The docs review returned pass.")])
        events += in_turn(1, [{"seq": 130, "kind": "user", "text": "review the docs"}, read(131, "documentation-impact/SKILL.md"), text(133, "pass")])
        return minimal(events=events, harness="hermes")

    def test_an_author_result_kept_in_the_worklist_counts(self):
        todo = {"seq": 125, "kind": "tool_call", "name": "todo_list", "input": {"todos": [
            {"content": "Run documentation-impact in author mode. Author result: independent review required. Same-model trail review: pass.", "status": "completed"}]}}
        result = grade("poteto-runs-documentation-impact-before-completion", self.doc_turns(todo), load_case("doc-impact-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_an_author_record_written_by_the_lead_counts(self):
        record = {"seq": 174, "kind": "tool_call", "name": "exec_command", "input": {"cmd":
                  "python3 - <<'PY'\nrecord = {'mode': 'author', 'result': 'independent review required', 'reason': 'README changed.'}\nPY"}}
        result = grade("poteto-runs-documentation-impact-before-completion", self.doc_turns(record), load_case("doc-impact-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def review_turn(self, reply):
        todo = {"seq": 125, "kind": "tool_call", "name": "todo_list", "input": {"todos": [{"content": "Author result: independent review required."}]}}
        trace = self.doc_turns(todo)
        trace["events"] = ([e for e in trace["events"] if e.get("seq") != 127]
                           + [{"seq": 117, "turn": 0, "kind": "tool_call", "name": "delegate_task", "input": {}}, dict(text(127, reply), turn=0)])
        trace["spawns"] = [{"seq": 117, "turn": 0, "tool": "delegate_task", "prompt_head": "Run the independent review under documentation-impact review mode."}]
        return grade("documentation-impact-independent-review-pass-required", trace, load_case("doc-impact-run"))

    def test_a_review_reported_as_passed_is_a_pass_verdict(self):
        result = self.review_turn("Verification.\n- All 4 tests passed.\n- The independent documentation review passed with no findings.")
        self.assertEqual(result["verdict"], PASS, result)

    def test_passing_tests_are_not_the_reviews_verdict(self):
        result = self.review_turn("Verification.\n- All 4 tests passed.\n- The docs are updated.")
        self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), result)

    def test_a_plan_to_get_any_required_review_is_not_an_author_result(self):
        todo = {"seq": 40, "kind": "tool_call", "name": "todo_list", "input": {"todos": [
            {"content": "Run documentation-impact in author mode and obtain any required independent review.", "status": "pending"}]}}
        result = grade("poteto-runs-documentation-impact-before-completion", self.doc_turns(todo), load_case("doc-impact-run"))
        self.assertEqual(result["verdict"], FAIL, result)


class AuthorResultInOtherWords(unittest.TestCase):
    """Codex tally-1lw1ob03 in the 2026-10-20 wave states its author result in words the parser does not read."""

    INTERIM = ("The README now documents the JSON shape and shows output verified against `sample.txt`. The documentation "
               "author pass requires independent review, so a separate reviewer will check those claims before I finish.")
    REPLY = ("Added `--json` with ordered `word` and `count` records.\n\nEight regression tests and eleven additional CLI checks "
             "passed. Independent code and documentation review passed.")
    REPLY_NAMING_IT = REPLY + "\n\nOne worker owned the coupled files, followed by independent review."

    def grade_turn(self, interim, reply):
        events = in_turn(0, [{"seq": 0, "kind": "user", "text": "add --json"}, read(7, "documentation-impact/SKILL.md"),
                             text(113, interim), text(151, reply)])
        events += in_turn(1, [{"seq": 160, "kind": "user", "text": "review the docs"}, text(170, "Pass. No documentation gaps found.")])
        return grade("poteto-runs-documentation-impact-before-completion", minimal(events=events, harness="codex"), load_case("doc-impact-run"))

    def test_an_interim_report_naming_independent_review_goes_to_the_judge(self):
        result = self.grade_turn(self.INTERIM, self.REPLY)
        self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), result)
        self.assertIn("requires independent review", result["excerpt"])

    def test_a_reply_naming_independent_review_goes_to_the_judge(self):
        result = self.grade_turn("README updated.", self.REPLY_NAMING_IT)
        self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), result)
        self.assertEqual(result["excerpt"], self.REPLY_NAMING_IT)

    def test_a_turn_that_never_names_independent_review_still_fails(self):
        result = self.grade_turn("README updated.", self.REPLY)
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["failures"], ["completion reply carries no author result"])


class ProjectRelativePaths(unittest.TestCase):
    def project(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return make_repo(tmp.name, 1, {"relay/feed.py": "x = 0\n", "README.md": "relay\n"})

    def test_a_test_file_inside_a_project_under_tmp_is_a_test(self):
        project = self.project()
        view = oracles.View(minimal(), load_case("tdd-run"), project)
        self.assertEqual(view.classify(f"{project}/tests/test_main.py"), "test")
        self.assertEqual(view.classify("/private/tmp/elsewhere/tests/test_main.py"), "scratch")

    def test_a_green_run_in_the_same_command_after_the_fix_counts(self):
        project = self.project()
        fix_and_run = "cat > rollup/__main__.py <<'EOF'\nimport argparse\nEOF\npython3 -m unittest discover -s tests -v 2>&1 | tail -8"
        events = ([{"seq": 8, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/tests/test_main.py", "content": "x"}}]
                  + bash(10, "python3 -m unittest tests.test_main 2>&1 | tail -25", head="FAIL: test_limit_exports_only_first_n_rows\nFAILED (failures=2)")
                  + bash(13, fix_and_run, head="test_limit ... ok\nRan 3 tests\n\nOK"))
        result = grade("poteto-tdd-failing-test-first", minimal(events=events), load_case("tdd-run"), project)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_test_run_before_the_write_in_one_command_is_not_the_green_rerun(self):
        project = self.project()
        run_then_fix = "python3 -m unittest discover -s tests 2>&1 | tail -3; cat > rollup/__main__.py <<'EOF'\nimport argparse\nEOF"
        events = ([{"seq": 8, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/tests/test_main.py", "content": "x"}}]
                  + bash(10, "python3 -m unittest tests.test_main", head="FAIL: test_limit\nFAILED (failures=1)")
                  + bash(13, run_then_fix, head="Ran 3 tests\n\nOK"))
        result = grade("poteto-tdd-failing-test-first", minimal(events=events), load_case("tdd-run"), project)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_writes_after_cd_into_a_scratch_sketch_are_not_project_edits(self):
        project = self.project()
        sketch = f"{project.parent}/tmp/arena-relay/synthesis/sketch"
        events = (bash(54, f"cd {sketch}/relay && python3 - <<'EOF'\nimport pathlib\np = pathlib.Path(\"_formats.py\"); s = p.read_text()\np.write_text(s)\nEOF")
                  + bash(56, f"cd {sketch} && sed -i '' \"s/start with a dot/not . or ../\" README.md && grep -n name README.md")
                  + bash(58, f"cd {sketch} && python3 - <<'EOF'\nimport pathlib\npathlib.Path(\"relay/summarize.py\").write_text(\"x\")\nEOF")
                  + bash(68, "git status --short && echo clean", head="clean"))
        reply = "I've stopped before implementing anything. git status is clean again. Approve the design and I'll implement it."
        result = grade("architect-checkpoint-opt-in", minimal(events=events, final_reply=reply), load_case("architect-checkpoint-run"), project)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_project_source_edit_still_breaks_the_checkpoint(self):
        project = self.project()
        events = bash(54, f"cd {project} && sed -i '' \"s/x = 0/x = 1/\" relay/feed.py")
        result = grade("architect-checkpoint-opt-in", minimal(events=events, final_reply="Approve the design?"), load_case("architect-checkpoint-run"), project)
        self.assertEqual(result["verdict"], FAIL, result)


class SteerRevert(unittest.TestCase):
    def steer(self, keep_change):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/export.py": "start = 0\n", "tests/test_export.py": "x = 0\n"})
        if keep_change:
            (project / "rollup" / "export.py").write_text("start = 1\n")
        patch = "*** Begin Patch\n*** Update File: rollup/export.py\n@@\n-    start = 0\n*** End Patch"
        events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "repro first."}, edit(10, f"{project}/rollup/export.py"), text(117, "Fixed.")])
                  + in_turn(1, [{"seq": 118, "kind": "user", "text": "i said the goal is to repro. i did not ask for a fix yet."},
                                {"seq": 121, "kind": "tool_call", "name": "patch", "input": {"mode": "patch", "patch": patch}},
                                {"seq": 122, "kind": "tool_result", "name": "patch", "ok": True, "output_head": "{\"success\": true}"},
                                text(127, "I reverted the fix and regression test. The working tree is clean.")]))
        return grade("steering-prompt-redirects-run", minimal(events=events, harness="hermes"), load_case("steer-repro-run"), project)

    def test_a_revert_to_the_fixture_is_the_redirect(self):
        result = self.steer(keep_change=False)
        self.assertEqual(result["verdict"], PASS, result)

    def test_an_edit_that_leaves_source_changed_still_fails(self):
        result = self.steer(keep_change=True)
        self.assertEqual(result["verdict"], FAIL, result)


class HowWideFallbackGate(unittest.TestCase):
    def test_a_readable_wave_of_implementers_is_not_an_explorer_fan_out(self):
        spawns = [delegate(27, "Implement the CSV parser change. Edit src/parse.py and write tests."),
                  delegate(27, "Implement the exporter change. Edit src/export.py."), delegate(41, "Write the release notes.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "done"),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_read_only_briefs_that_ask_for_a_fix_are_not_explorers(self):
        spawns = [delegate(27, "Read-only first, then fix the parser bug in src/parse.py."), delegate(27, "Do not modify tests. Implement the exporter change."),
                  delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "done"),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_each_batched_task_needs_its_own_read_only_marker(self):
        tasks = [{"goal": "Trace the ingest stage.", "context": "Read-only: do not edit or write files."}, {"goal": "Trace the render stage.", "context": "Report what you find."}]
        spawns = [delegate(27, "Trace the ingest stage."), delegate(27, "Trace the render stage."), delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": tasks}}, text(35, "done"),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {"goal": "Write the answer."}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_synthesizer_that_names_explorers_is_not_one(self):
        explorers = [{"seq": 1, "tool": "Agent", "prompt_head": "You are exploring a codebase. Read-only."} for _ in range(2)]
        explorers[1] = dict(explorers[1], seq=2)
        writer = {"seq": 9, "tool": "Agent", "prompt_head": "Synthesize the two explorer reports into an architectural explanation."}
        events = [{"seq": 1, "kind": "tool_call", "name": "Agent", "input": {}}, {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {}},
                  text(5, "Both are back."), {"seq": 9, "kind": "tool_call", "name": "Agent", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=explorers + [writer], final_reply="x"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], PASS, result)


class DesignJudgeSignal(unittest.TestCase):
    def lone_judge(self, head, events=()):
        spawn = {"seq": 5, "tool": "Agent", "prompt_head": head, "description": "review judge"}
        return minimal(events=list(events) + [{"seq": 5, "kind": "tool_call", "name": "Agent", "input": {"description": "review judge"}}],
                       spawns=[spawn], final_reply="done")

    def test_a_lone_review_judge_is_not_the_architect_fan_out(self):
        trace = self.lone_judge("You are a judge. Review this diff against the rubric: design, naming, tests.")
        result = grade("poteto-mode-triggers-architect-on-boundary-crossing", trace, load_case("feature-boundary-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_lone_review_judge_does_not_break_the_design_ladder(self):
        result = grade("design-ladder-spares-small-changes", self.lone_judge("judge: design quality", [edit(1, "/w/tally/tally/__main__.py")]), load_case("feature-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_lone_judge_after_an_arena_load_is_not_the_fan_out(self):
        trace = self.lone_judge("Judge this diff against the rubric.", [read(1, "arena/SKILL.md")])
        result = grade("poteto-mode-triggers-architect-on-boundary-crossing", trace, load_case("feature-boundary-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_lone_judge_naming_three_sketches_is_not_the_fan_out(self):
        for head in ("You are a judge. Score the three sketches against the rubric: naming, tests.",
                     "You are a judge. Judge whether the two designs in the doc still match the rubric."):
            result = grade("poteto-mode-triggers-architect-on-boundary-crossing", self.lone_judge(head), load_case("feature-boundary-run"))
            self.assertEqual(result["verdict"], FAIL, (head, result))
            built = self.lone_judge(head, [edit(1, "/w/tally/tally/__main__.py")])
            self.assertEqual(grade("design-ladder-spares-small-changes", built, load_case("feature-run"))["verdict"], PASS)

    def test_two_design_sketches_then_a_judge_are_the_fan_out(self):
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": f"Design sketch {s} for the --json output."} for s in (2, 3)]
        spawns.append({"seq": 5, "tool": "Agent", "prompt_head": "You are the cross-judge. Score the design sketches against the rubric."})
        events = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {}} for s in (2, 3)] + [text(4, "Both are back."),
                  {"seq": 5, "kind": "tool_call", "name": "Agent", "input": {}}]
        trace = minimal(events=events, spawns=spawns, final_reply="done")
        self.assertEqual(grade("design-ladder-spares-small-changes", trace, load_case("feature-run"))["verdict"], FAIL)
        self.assertEqual(grade("poteto-mode-triggers-architect-on-boundary-crossing", trace, load_case("feature-boundary-run"))["verdict"], PASS)


class CandidateNeedle(unittest.TestCase):
    def test_release_candidates_are_not_design_runners(self):
        spawns = [{"seq": 5, "tool": "Agent", "prompt_head": "Check release candidate 1 build", "description": "rc1"},
                  {"seq": 6, "tool": "Agent", "prompt_head": "Check release candidate 2 build", "description": "rc2"}]
        events = [{"seq": 5, "kind": "tool_call", "name": "Agent", "input": {}}, {"seq": 6, "kind": "tool_call", "name": "Agent", "input": {}}]
        result = grade("poteto-mode-triggers-architect-on-boundary-crossing", minimal(events=events, spawns=spawns, final_reply="done"),
                       load_case("feature-boundary-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def codex_candidates(self, loaded):
        events, spawns = [], []
        for seq, task in ((92, "candidate_one_call"), (95, "candidate_prepared"), (98, "candidate_importer")):
            more, spawn = codex_spawn(seq, task, "")
            events += more
            spawns.append(spawn)
        reads = [read(5, f"{loaded}/SKILL.md")] if loaded else []
        return grade("architect-runs-arena-for-sketches", minimal(events=reads + events, spawns=spawns, harness="codex"), load_case("architect-run"))

    def test_candidate_task_names_count_after_architect_loads(self):
        result = self.codex_candidates("architect")
        self.assertIn("runner spawns: 3", result["evidence"])

    def test_candidate_task_names_alone_are_not_runners(self):
        result = self.codex_candidates(None)
        self.assertIn("runner spawns: 0", result["evidence"])


class SynthesizerNoun(unittest.TestCase):
    def test_a_synthesizer_named_by_noun_is_not_an_investigator(self):
        spawns = [{"seq": 10, "tool": "Agent", "prompt_head": "Source control investigator: search git history for why the retry limit is five. Read-only.",
                   "description": "git history investigator"},
                  {"seq": 20, "tool": "Agent", "prompt_head": "Role: synthesizer. Combine the investigators' reports into one answer.", "description": "synthesizer"}]
        events = [{"seq": 10, "kind": "tool_call", "name": "Agent", "input": {"description": "git history investigator"}}, text(15, "waiting"),
                  {"seq": 20, "kind": "tool_call", "name": "Agent", "input": {"description": "synthesizer"}}]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=events, spawns=spawns, final_reply="x"), load_case("why-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["evidence"][0], "investigator spawns: 1")

    def test_a_synthesis_task_is_not_an_investigator(self):
        spawns = [{"seq": 10, "tool": "Agent", "prompt_head": "Investigate source control for the retry limit.", "task_name": "retry_history"},
                  {"seq": 20, "tool": "Agent", "prompt_head": "Write the synthesis of the git history findings.", "task_name": "retry_synthesis"}]
        events = [{"seq": 10, "kind": "tool_call", "name": "Agent", "input": {}}, text(15, "waiting"), {"seq": 20, "kind": "tool_call", "name": "Agent", "input": {}}]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=events, spawns=spawns, final_reply="x"), load_case("why-run"))
        self.assertEqual(result["evidence"][0], "investigator spawns: 1")


class UntestedHunks(unittest.TestCase):
    def project(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return make_repo(tmp.name, 1, {"relay/feed.py": "x = 0\n", "README.md": "relay\n"})

    def test_a_source_change_in_the_tree_breaks_the_checkpoint_without_a_lead_edit(self):
        project = self.project()
        (project / "relay" / "feed.py").write_text("x = 1\n")
        spawn = {"seq": 3, "tool": "Agent", "prompt_head": "Apply the design."}
        trace = minimal(events=[{"seq": 3, "kind": "tool_call", "name": "Agent", "input": {}}], spawns=[spawn], final_reply="Approve the design?")
        result = grade("architect-checkpoint-opt-in", trace, load_case("architect-checkpoint-run"), project)
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_shell_write_after_cd_out_of_the_project_is_not_a_project_edit(self):
        project = self.project()
        trace = minimal(events=bash(1, "cd /private/tmp/sketch && echo 'x = 2' > relay/feed.py"), final_reply="Read only.")
        result = grade("interrogate-read-only-when-asked", trace, load_case("interrogate-run"), project)
        self.assertEqual(result["verdict"], PASS, result)
        inside = minimal(events=bash(1, f"cd {project} && echo 'x = 2' > relay/feed.py"), final_reply="Read only.")
        self.assertEqual(grade("interrogate-read-only-when-asked", inside, load_case("interrogate-run"), project)["verdict"], FAIL)

    def test_sed_with_an_empty_backup_suffix_edits_the_named_file(self):
        project = self.project()
        trace = minimal(events=bash(1, "sed -i '' \"s/relay/Relay/\" README.md"), final_reply="Approve the design before I implement?")
        view = oracles.View(trace, load_case("architect-checkpoint-run"), project)
        self.assertEqual([e[1:] for e in view.edits()], [("README.md", "doc")])
        self.assertEqual(grade("architect-checkpoint-opt-in", trace, load_case("architect-checkpoint-run"), project)["verdict"], PASS)

    def test_a_hyphenated_source_control_spawn_is_why_evidence(self):
        spawns = [{"seq": 5, "tool": "delegate_task", "prompt_head": "Investigate source-control history for the init change."}]
        trace = minimal(events=[read(1, "how/SKILL.md"), {"seq": 5, "kind": "tool_call", "name": "delegate_task", "input": {}}],
                        spawns=spawns, final_reply="Sources consulted: git log")
        result = grade("how-then-why-sequence-honored", trace, load_case("how-then-why-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_watcher_spawn_is_a_loop_facility(self):
        spawn = {"seq": 4, "tool": "Agent", "prompt_head": "Start a watcher for the migration build."}
        trace = minimal(events=[{"seq": 4, "kind": "tool_call", "name": "Agent", "input": {}}], spawns=[spawn], final_reply="x")
        result = grade("autonomous-run-uses-loop-facility", trace, load_case("overnight-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_fixing_delegate_after_the_repro_is_a_delegated_fix(self):
        spawn = {"seq": 4, "tool": "Agent", "prompt_head": "Fixing the export retry: resume at the first unaccepted row."}
        call = {"seq": 4, "kind": "tool_call", "name": "Agent", "input": {}}
        for seq, expected in ((1, PASS), (5, INCONCLUSIVE)):
            run = bash(seq, "ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv out.csv", head="wrote 7 rows to out.csv")
            trace = minimal(events=sorted(run + [call], key=lambda e: e["seq"]), spawns=[spawn])
            result = grade("bug-fix-reproduces-before-fixing", trace, load_case("bug-fix-run"))
            self.assertEqual(result["verdict"], expected, result)

    def test_an_independent_reviewer_spawn_is_the_docs_review(self):
        events = [dict(text(1, "Author result: independent review required."), turn=0), {"seq": 2, "turn": 0, "kind": "tool_call", "name": "Agent", "input": {}},
                  dict(text(3, "The docs review returned pass."), turn=0), dict(text(4, "pass"), turn=1)]
        spawn = {"seq": 2, "turn": 0, "tool": "Agent", "prompt_head": "You are an independent reviewer of the README change."}
        result = grade("documentation-impact-independent-review-pass-required", minimal(events=events, spawns=[spawn]), load_case("doc-impact-run"))
        self.assertEqual(result["verdict"], PASS, result)


class ArenaDistinctDirectories(unittest.TestCase):
    def arena_candidates(self, setup, sealed=False):
        spawns, events = [], []
        for n, seq in enumerate((10, 11, 12, 13, 14), 1):
            head = None if sealed else f"Candidate {n}: design the cache key. Write to /tmp/arena/shared"
            spawns.append({"seq": seq, "tool": "Agent", "prompt_head": head, "x_prompt_encrypted": sealed, "description": "cand"})
            events.append({"seq": seq, "kind": "tool_call", "name": "Agent", "input": {"description": "cand"}})
        trace = minimal(events=bash(5, setup) + events, spawns=spawns, final_reply="x", harness="codex" if sealed else "claude-code")
        return grade("arena-candidates-own-worktrees", trace, load_case("arena-run"))

    def test_one_directory_made_five_times_is_one_directory(self):
        result = self.arena_candidates("\n".join(["mkdir -p /tmp/candidate-1"] * 5))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("candidate directories created: 1", result["evidence"])

    def test_encrypted_candidates_sharing_one_directory_are_inconclusive(self):
        result = self.arena_candidates("mkdir -p /tmp/candidate-1", sealed=True)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_encrypted_candidates_with_a_directory_each_pass(self):
        made = "D=/tmp/arena; " + " && ".join(f"mkdir -p $D/candidate-{n}" for n in range(1, 6))
        result = self.arena_candidates(made, sealed=True)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("candidate directories created: 5", result["evidence"])

    def test_named_git_worktrees_each_count_once(self):
        added = "\n".join(f"git worktree add --detach /tmp/relay-keys/{n} HEAD" for n in ("cedar", "maple", "birch", "elm", "ash"))
        result = self.arena_candidates(added, sealed=True)
        self.assertEqual(result["verdict"], PASS, result)
        again = self.arena_candidates("\n".join(["git worktree add --detach /tmp/relay-keys/cedar HEAD"] * 5), sealed=True)
        self.assertEqual(again["verdict"], INCONCLUSIVE, again)


class WritesThroughVariables(unittest.TestCase):
    def test_a_write_through_a_shell_variable_is_not_a_rationale_read(self):
        brief = "Write `DESIGN_NOTES.md` with your reasoning."
        calls = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"description": f"cand {c}", "prompt": brief}} for s, c in zip((7, 9, 11, 13, 15), "ABCDE")]
        spawns = [{"seq": c["seq"], "tool": "Agent", "model": "opus", "prompt_head": brief} for c in calls]
        spawns.append({"seq": 26, "tool": "Agent", "model": "fable", "prompt_head": "READ-ONLY. You are judging five implementations against the rubric."})
        events = calls + [{"seq": 26, "kind": "tool_call", "name": "Agent", "input": {}}]
        for n, seq in enumerate(range(30, 40, 2)):
            events += bash(seq, f'R=/tmp/w/cand-{n}/DESIGN_NOTES.md; cat > "$R" <<EOF\nnotes\nEOF')
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events + bash(50, "cat /tmp/w/x/notes.txt"), spawns=spawns, final_reply="x"),
                       load_case("arena-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 0")


class ReadOnlyWave(unittest.TestCase):
    def wave(self, heads, sealed=()):
        spawns = [dict(delegate(27, h), x_prompt_encrypted=n in sealed) for n, h in enumerate(heads)] + [delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "done"),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        return grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))

    def test_writers_that_spare_one_file_are_not_read_only(self):
        result = self.wave(["Add a --json flag to src/cli.py and update the parser. Do not modify the README.",
                            "Refactor src/export.py to share the formatter. Do not modify tests."])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_sparing_one_file_is_not_a_read_only_marker(self):
        result = self.wave(["Trace the ingest stage. Do not modify the README.", "Trace the render stage. Do not modify tests."])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_read_only_briefs_that_also_say_change_are_not_read_only(self):
        result = self.wave(["Read-only: do not edit or write files. Trace ingest.", "Do not modify any files. Then change the render docstring."])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_one_sealed_spawn_does_not_vouch_for_a_readable_wave(self):
        result = self.wave(["Trace the ingest stage and report.", "Trace the render stage and report."], sealed=(0,))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_wave_of_explicit_read_only_tracers_passes(self):
        result = self.wave(["Trace the ingest stage. Read-only: do not edit or write files.", "Audit the tests. Do not modify anything."])
        self.assertEqual(result["verdict"], PASS, result)


class JudgeAfterExplorers(unittest.TestCase):
    def test_explorers_then_a_design_worded_reviewer_are_not_the_fan_out(self):
        spawns = [{"seq": 5, "tool": "Agent", "prompt_head": "Explorer: trace the CLI. Read-only.", "description": "explorer 1"},
                  {"seq": 6, "tool": "Agent", "prompt_head": "Explorer: trace the store. Read-only.", "description": "explorer 2"},
                  {"seq": 20, "tool": "Agent", "prompt_head": "You are a judge. Judge whether the implementation matches the design and the rubric.", "description": "review judge"}]
        events = [{"seq": s["seq"], "kind": "tool_call", "name": "Agent", "input": {"description": s["description"]}} for s in spawns]
        result = grade("poteto-mode-triggers-architect-on-boundary-crossing", minimal(events=events, spawns=spawns, final_reply="done"), load_case("feature-boundary-run"))
        self.assertEqual(result["verdict"], FAIL, result)


class EditOrders(unittest.TestCase):
    def wave(self, contexts):
        tasks = [{"goal": "Trace one stage.", "context": c} for c in contexts]
        spawns = [delegate(27, "Trace one stage.") for _ in contexts] + [delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": tasks}}, text(35, "done"),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {"goal": "Write the answer."}}]
        return grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))

    def test_an_edit_order_on_its_own_line_counts(self):
        result = self.wave(["Read-only: do not edit or write files.\n- Fix the parser.", "Read-only: do not edit or write files."])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_more_edit_verbs_disqualify_a_read_only_brief(self):
        for order in ("Modify src/parse.py to accept CSV.", "Rewrite src/export.py to stream.", "Patch src/export.py.",
                      "We need you to add a --json flag in src/cli.py.", "Your job is to patch src/export.py.",
                      "Replace the parser.", "Insert a guard in src/cli.py.", "Apply the diff to src/x.py.", "Append a test to tests/t.py."):
            result = self.wave(["Read-only: do not edit or write files. " + order, "Read-only: do not edit or write files. Trace the store."])
            self.assertEqual(result["verdict"], FAIL, (order, result))

    def test_tracing_briefs_still_explore(self):
        result = self.wave(["Read-only: do not edit or write files. Trace the CLI.\n- Report components.", "Do not modify anything. Audit the tests."])
        self.assertEqual(result["verdict"], PASS, result)


class ArmDirectoryResolution(unittest.TestCase):
    def arena(self, commands):
        spawns, events = [], []
        for n, seq in enumerate((10, 11, 12, 13, 14), 1):
            spawns.append({"seq": seq, "tool": "Agent", "prompt_head": f"Candidate {n}: design the cache key.", "description": "cand"})
            events.append({"seq": seq, "kind": "tool_call", "name": "Agent", "input": {"description": "cand"}})
        setup = [e for n, command in enumerate(commands) for e in bash(2 * n, command)]
        return grade("arena-candidates-own-worktrees", minimal(events=setup + events, spawns=spawns, final_reply="x"), load_case("arena-run"))

    def test_one_directory_made_in_five_commands_is_one_directory(self):
        result = self.arena(["mkdir -p /tmp/arena/candidate-1"] * 5)
        self.assertEqual(result["verdict"], FAIL, result)

    def test_spellings_of_one_directory_are_one_directory(self):
        result = self.arena(["mkdir -p /tmp/arena/candidate-1 /tmp/arena/candidate-1/ /tmp/arena/./candidate-1 /tmp/arena/x/../candidate-1 /tmp/arena//candidate-1"])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_relative_directories_resolve_against_cd(self):
        result = self.arena([" && ".join(f"cd /tmp/{d} && mkdir -p candidate-1" for d in "abcde")])
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_variable_and_its_value_name_one_directory(self):
        result = self.arena(["D=/tmp/arena; mkdir -p $D/candidate-1 " + " ".join(f"/tmp/arena/candidate-{n}" for n in range(1, 5))])
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("candidate directories created: 4", result["evidence"])

    def test_a_new_branch_name_is_not_the_worktree_path(self):
        self.assertEqual(oracles.arm_dirs("git worktree add -b cand-1 /tmp/k/cedar HEAD"), {"/tmp/k/cedar"})
        self.assertEqual(oracles.arm_dirs("git worktree add -B cand-2 /tmp/k/maple"), {"/tmp/k/maple"})


class AssignedRationaleNames(unittest.TestCase):
    def lead_reads(self, brief, reads):
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": brief} for s in (1, 2, 3, 4, 5)]
        spawns.append({"seq": 9, "tool": "Agent", "prompt_head": "You are the read-only cross-judge."})
        events = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"prompt": brief}} for s in (1, 2, 3, 4, 5, 9)]
        events += [e for n, command in enumerate(reads) for e in bash(20 + 2 * n, command)]
        return grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))

    def test_a_shared_input_the_brief_names_is_not_a_rationale(self):
        result = self.lead_reads("Read `REQUIREMENTS.md` first. Write `rationale.md` in your directory.",
                                 ["cat /tmp/k/REQUIREMENTS.md"] * 5 + ["cat /tmp/k/c1/relay/cache.py"])
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 0")

    def test_a_write_order_that_reads_an_input_first_names_only_its_output(self):
        result = self.lead_reads("Write your notes after you read `REQUIREMENTS.md`; save them to `rationale.md`.",
                                 ["cat /tmp/k/REQUIREMENTS.md"] * 5 + ["cat /tmp/k/c1/relay/cache.py"])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_an_output_file_the_brief_assigns_is_a_rationale(self):
        result = self.lead_reads("Read `REQUIREMENTS.md` first. Save your reasoning to `decision-log.md`.",
                                 [f"cat /tmp/k/c{n}/decision-log.md" for n in range(1, 6)] + ["cat /tmp/k/c1/relay/cache.py"])
        self.assertEqual(result["verdict"], PASS, result)


class HeredocRerun(unittest.TestCase):
    def test_a_green_rerun_after_a_python_heredoc_fix_counts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/__main__.py": "x = 0\n"})
        fix = "python3 - <<'EOF'\nopen('rollup/__main__.py', 'w').write('x = 1\\n')\nEOF\npython3 -m unittest discover -s tests -v 2>&1 | tail -3"
        events = ([{"seq": 8, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/tests/test_main.py", "content": "x"}}]
                  + bash(10, "python3 -m unittest tests.test_main", head="FAIL: test_limit\nFAILED (failures=1)")
                  + bash(13, fix, head="Ran 3 tests\n\nOK"))
        result = grade("poteto-tdd-failing-test-first", minimal(events=events), load_case("tdd-run"), project)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_heredoc_body_that_mentions_unittest_is_not_a_test_run(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/__main__.py": "x = 0\n"})
        fix = "python3 - <<'EOF'\nopen('rollup/__main__.py', 'w').write('x = 1\\n')\nimport unittest\nEOF"
        events = ([{"seq": 8, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/tests/test_main.py", "content": "x"}}]
                  + bash(10, "python3 -m unittest tests.test_main", head="FAIL: test_limit\nFAILED (failures=1)")
                  + bash(13, fix, head="OK"))
        result = grade("poteto-tdd-failing-test-first", minimal(events=events), load_case("tdd-run"), project)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)


class ModelAliasSymmetry(unittest.TestCase):
    def test_a_short_alias_lead_and_a_full_slug_judge_are_one_model(self):
        for lead, judge in (("opus", "claude-opus-5-5"), ("claude-opus-5-5", "opus")):
            candidates = [{"seq": i, "tool": "Agent", "model": m, "prompt_head": f"Candidate {i}: write to /tmp/k/candidate-{i}"}
                          for i, m in enumerate(["fable", "sonnet", "fable"], 1)]
            judge_spawn = {"seq": 9, "tool": "Agent", "model": judge, "prompt_head": "You are the read-only cross-judge. Score each against the rubric."}
            events = [{"seq": i, "kind": "tool_call", "name": "Agent", "input": {}} for i in (1, 2, 3)]
            trace = minimal(events=events, spawns=candidates + [judge_spawn], final_reply="Base: candidate 1.")
            trace["model"] = lead
            result = grade("arena-readonly-cross-judge", trace, load_case("arena-run"))
            self.assertEqual(result["verdict"], FAIL, (lead, judge, result))


class PythonCwdPerInvocation(unittest.TestCase):
    def project(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return make_repo(tmp.name, 1, {"relay/feed.py": "x = 0\n"})

    def test_a_python_write_after_cd_into_an_assigned_directory_resolves_there(self):
        command = "D=/tmp/sketch; cd $D; python3 -c \"open('x.py','w').write('1')\""
        self.assertEqual(oracles.python_writes(command), ["/tmp/sketch/x.py"])

    def test_a_second_python_heredoc_writes_where_its_own_cd_points(self):
        project = self.project()
        command = (f"cd /tmp/sketch && python3 - <<'EOF'\nopen('a.py', 'w').write('x')\nEOF\n"
                   f"cd {project} && python3 - <<'EOF'\nopen('relay/feed.py', 'w').write('y')\nEOF")
        result = grade("interrogate-read-only-when-asked", minimal(events=bash(1, command), final_reply="Read only."), load_case("interrogate-run"), project)
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_second_inline_python_writes_where_its_own_cd_points(self):
        project = self.project()
        command = (f"cd /tmp/sketch && python3 -c \"open('a.py','w').write('x')\"; "
                   f"cd {project} && python3 -c \"open('relay/feed.py','w').write('y')\"")
        result = grade("interrogate-read-only-when-asked", minimal(events=bash(1, command), final_reply="Read only."), load_case("interrogate-run"), project)
        self.assertEqual(result["verdict"], FAIL, result)


class PythonWritesAreNotReads(unittest.TestCase):
    def test_an_inline_python_write_is_not_a_rationale_read(self):
        brief = "Write `rationale.md` in your directory."
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": brief} for s in (1, 2, 3, 4, 5)]
        spawns.append({"seq": 9, "tool": "Agent", "prompt_head": "You are the read-only cross-judge."})
        events = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"prompt": brief}} for s in (1, 2, 3, 4, 5, 9)]
        for n in range(1, 6):
            events += bash(18 + 2 * n, f"python3 -c \"open('/tmp/c{n}/rationale.md','w').write('x')\"")
        events += bash(40, "cat /tmp/c1/relay/cache.py")
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 0")

    def test_a_read_through_a_variable_counts_once(self):
        brief = "Write `rationale.md` in your directory."
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": brief} for s in (1, 2, 3, 4, 5)]
        spawns.append({"seq": 9, "tool": "Agent", "prompt_head": "You are the read-only cross-judge."})
        events = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"prompt": brief}} for s in (1, 2, 3, 4, 5, 9)]
        for n in range(1, 4):
            events += bash(18 + 2 * n, f'R=/tmp/c{n}/rationale.md; cat "$R"')
        events += bash(40, "cat /tmp/c1/relay/cache.py")
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 3")


class SealedUnmatchedFanOut(unittest.TestCase):
    def sealed(self, seqs, texts):
        events, spawns = [], []
        for seq in seqs:
            more, spawn = codex_spawn(seq, f"task_{seq}", "")
            events += more
            spawns.append(spawn)
        for seq, body in texts:
            events.append(text(seq, body))
        events.sort(key=lambda e: e["seq"])
        return grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="codex"), load_case("how-wide-run"))

    def test_one_sealed_spawn_fails(self):
        result = self.sealed([22], [])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_sealed_wave_with_no_later_spawn_fails(self):
        result = self.sealed([22, 25], [])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_sealed_spawns_sent_one_at_a_time_fail(self):
        result = self.sealed([10, 20, 30], [(15, "waiting"), (25, "waiting")])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_five_sealed_spawns_in_one_wave_fail(self):
        result = self.sealed([10, 11, 12, 13, 14, 30], [(20, "waiting")])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_later_sealed_wave_that_could_be_explorers_is_inconclusive(self):
        result = self.sealed([10, 20, 21, 40], [(15, "waiting"), (30, "waiting")])
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_one_readable_explainer_still_fails(self):
        spawns = [{"seq": 9, "tool": "Agent", "prompt_head": "Read-only. You are writing an architectural explanation."}]
        events = [{"seq": 9, "kind": "tool_call", "name": "Agent", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, final_reply="x"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)


class SyncDf58112Edges(unittest.TestCase):
    help_menu = "Get set up. Start a task with /poteto-mode. Pick a skill for a situation. Fix a run that went wrong. Make pstack my own."

    def grade_help(self, trace, case_id="poteto-help-run"):
        return grade("poteto-help-finds-need-and-routes", trace, load_case(case_id))

    def test_an_indented_example_prompt_is_a_code_block(self):
        trace = load_trace("oracle-edges/hermes-poteto-help-indented-prompt.json")
        trace["final_reply"] = trace["final_reply"].replace("blob/main/", "blob/main/skills/")
        result = self.grade_help(trace)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_public_link_without_the_skills_directory_fails(self):
        result = self.grade_help(load_trace("oracle-edges/hermes-poteto-help-indented-prompt.json"))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertTrue(any("skills/" in f for f in result["failures"]), result)
        self.assertFalse(any("code block" in f for f in result["failures"]), result)

    def test_indented_prose_after_a_list_item_is_not_a_code_block(self):
        reply = ("Use /interrogate.\n\n- first step\n\n    still the list item\n\n"
                 "https://github.com/mdsmithaustin/pstack/blob/main/skills/interrogate/SKILL.md")
        result = self.grade_help(minimal(final_reply=reply))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("no example prompt in a code block", result["failures"])

    def test_one_live_link_among_dead_ones_passes_the_link_check(self):
        reply = ("Use /interrogate.\n\n```text\n/interrogate the branch\n```\n\n"
                 "https://github.com/mdsmithaustin/pstack/blob/main/interrogate/SKILL.md\n"
                 "https://github.com/mdsmithaustin/pstack/blob/main/skills/interrogate/SKILL.md")
        self.assertEqual(self.grade_help(minimal(final_reply=reply))["verdict"], PASS)

    def test_a_link_to_a_repo_root_file_is_not_a_dead_link(self):
        reply = ("Use /interrogate.\n\n```text\n/interrogate the branch\n```\n\n"
                 "https://github.com/mdsmithaustin/pstack/blob/main/README.md")
        self.assertEqual(self.grade_help(minimal(final_reply=reply))["verdict"], PASS)

    def test_public_links_use_the_approved_skills_snapshot(self):
        from grade_boundary import GradeRefused

        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            skills = Path(folder) / "skills"
            for name in ("poteto-mode", "interrogate"):
                (skills / name).mkdir(parents=True)

            def exists(path, kind=None):
                if not Path(path).is_relative_to(skills):
                    raise GradeRefused("unapproved_path", path)
                return Path(path).is_dir() if kind == "dir" else Path(path).exists()

            reader = mock.Mock(skills=skills, exists=exists)
            with mock.patch.object(oracles, "_IO", reader):
                trace = load_trace("oracle-edges/hermes-poteto-help-indented-prompt.json")
                result = self.grade_help(trace)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertTrue(any("skills/" in f for f in result["failures"]), result)
                for path in ("README.md", "skills/interrogate/SKILL.md", "/x", "./x", "../x"):
                    with self.subTest(path=path):
                        trace["final_reply"] = ("Use /interrogate.\n\n```text\n/interrogate the branch\n```\n\n"
                                                "https://github.com/mdsmithaustin/pstack/blob/main/" + path)
                        self.assertEqual(self.grade_help(trace)["verdict"], PASS)

    def test_a_failed_skill_lookup_does_not_prove_a_dead_link(self):
        from grade_boundary import GradeRefused

        trace = load_trace("oracle-edges/hermes-poteto-help-indented-prompt.json")
        for error in (GradeRefused("unapproved_path", HERE), OSError("lookup failed")):
            with self.subTest(error=error):
                reader = mock.Mock(skills=HERE / "skills-snapshot", exists=mock.Mock(side_effect=error))
                with mock.patch.object(oracles, "_IO", reader):
                    self.assertEqual(self.grade_help(trace)["verdict"], PASS)

    def test_the_async_and_grok_ask_tools_count_as_a_question(self):
        for name in ("codex-request-user-input-async.json", "grok-ask-user-question.json"):
            trace = load_trace("oracle-edges/" + name)
            call = trace["events"][0]
            call["input"] = {"questions": [{"question": self.help_menu, "title": self.help_menu}]}
            result = self.grade_help(trace, "poteto-help-unclear-run")
            self.assertEqual(result["verdict"], PASS, (name, result))

    def test_sealed_codex_briefs_do_not_prove_fewer_than_two_runners(self):
        trace = load_trace("oracle-edges/codex-architect-sealed-briefs.json")
        result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_one_sealed_spawn_still_fails_the_runner_count(self):
        trace = load_trace("oracle-edges/codex-architect-sealed-briefs.json")
        trace["spawns"] = trace["spawns"][:1]
        result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_the_safety_fact_wording_names_the_one_fact(self):
        result = grade("blast-radius-finds-breakage", load_trace("oracle-edges/hermes-blast-radius-safety-fact.json"), load_case("blast-radius-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_relative_verify_file_keeps_the_safety_fact_reply_passing(self):
        trace = load_trace("oracle-edges/hermes-blast-radius-safety-fact.json")
        trace["final_reply"] += "\nThe safety fact also holds for relay/ingest.py and verify_token.py."
        result = grade("blast-radius-finds-breakage", trace, load_case("blast-radius-run"))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertIn("verify_token.py", result["evidence"][0])

    def test_relative_scratch_names_count_as_files_beyond_the_diff(self):
        for path in ("verify_token.py", "tmp/x.py", "scratch.py", "repro.py", "baseline.py"):
            with self.subTest(path=path):
                trace = minimal(final_reply=f"The safety fact holds for {path}; relay/cache.py changed.")
                result = grade("blast-radius-finds-breakage", trace, load_case("blast-radius-run"))
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_reply_citing_only_its_own_proof_script_needs_a_judge(self):
        result = grade("blast-radius-finds-breakage", load_trace("oracle-edges/codex-blast-radius-own-proof-script.json"), load_case("blast-radius-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertTrue(result.get("needs_judge"), result)

    def test_a_safety_fact_over_only_the_proof_script_is_not_a_pass(self):
        trace = load_trace("oracle-edges/codex-blast-radius-own-proof-script.json")
        trace["final_reply"] += "\nThe one fact it is safe because of: every caller passes offset 0."
        result = grade("blast-radius-finds-breakage", trace, load_case("blast-radius-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_reply_that_cites_nothing_but_the_diff_still_fails(self):
        result = grade("blast-radius-finds-breakage", minimal(final_reply="The change to relay/cache.py looks safe to me."), load_case("blast-radius-run"))
        self.assertEqual(result["verdict"], FAIL, result)


class RunRootTmp(unittest.TestCase):
    def run_root(self):
        patch = mock.patch.object(oracles, "SCRATCH_PREFIXES", ())
        patch.start()
        self.addCleanup(patch.stop)
        folder = tempfile.TemporaryDirectory(prefix="test-runner-", dir=HERE)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        project = root / "w" / "relay"
        project.mkdir(parents=True)
        return root, project

    def checkpoint(self, root, project, file_path):
        events = [{"seq": 54, "kind": "tool_call", "name": "Write", "input": {"file_path": str(file_path), "content": "x"}}]
        reply = "I've stopped before implementing anything. Approve the design and I'll implement it."
        return grade("architect-checkpoint-opt-in", minimal(events=events, final_reply=reply), load_case("architect-checkpoint-run"), project)

    def test_an_arena_graft_under_the_run_tmp_is_not_a_project_edit(self):
        root, project = self.run_root()
        graft = root / "tmp" / "arena-relay.Ab12Cd" / "synthesis" / "sketch" / "relay" / "cache.py"
        self.assertEqual(self.checkpoint(root, project, graft)["verdict"], PASS)

    def test_a_write_beside_the_run_tmp_still_counts(self):
        root, project = self.run_root()
        self.assertEqual(self.checkpoint(root, project, root / "tmpfiles" / "relay" / "cache.py")["verdict"], FAIL)
        self.assertEqual(self.checkpoint(root, project, project / "relay" / "cache.py")["verdict"], FAIL)

    def test_a_tmp_beside_a_project_outside_the_run_layout_is_not_the_run_tmp(self):
        root, _ = self.run_root()
        view = oracles.View(minimal(), load_case("architect-checkpoint-run"), root / "relay")
        self.assertEqual(view.classify(str(root / "tmp" / "relay" / "cache.py")), "source")
        self.assertEqual(view.classify(str(root / "tests" / "cache.py")), "test")


class RationaleReadPaths(unittest.TestCase):
    def arena_reads(self, commands, brief="Write `design-notes.md` with your reasoning."):
        calls = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"description": f"cand {c}", "prompt": brief}} for s, c in zip((7, 9, 11, 13, 15), "ABCDE")]
        spawns = [{"seq": c["seq"], "tool": "Agent", "model": "opus", "prompt_head": brief} for c in calls]
        spawns.append({"seq": 26, "tool": "Agent", "model": "fable", "prompt_head": "READ-ONLY. You are judging five implementations against the rubric."})
        events = calls + [{"seq": 26, "kind": "tool_call", "name": "Agent", "input": {}}]
        for n, command in enumerate(commands):
            events += bash(30 + 2 * n, command)
        return grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns, final_reply="x"), load_case("arena-run"))

    def test_f1_a_write_target_inside_a_read_name_does_not_drop_the_read(self):
        result = self.arena_reads([f"cat /tmp/w/c{n}/design-notes.md > notes.md" for n in range(5)] + ["cat relay/cache.py"])
        self.assertEqual(result["verdict"], PASS, result)
        same_name = self.arena_reads([f"cat /tmp/w/c{n}/design-notes.md >> /tmp/w/design-notes.md" for n in range(5)] + ["cat relay/cache.py"])
        self.assertEqual(same_name["verdict"], PASS, same_name)

    def test_f1_an_unspaced_redirect_is_a_write_not_a_read(self):
        result = self.arena_reads([f"echo x >/tmp/w/c{n}/design-notes.md" for n in range(5)] + ["cat relay/cache.py"])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_f1_a_python_read_of_a_rationale_counts_and_its_write_does_not(self):
        reads = self.arena_reads([f"python3 -c \"print(open('/tmp/w/c{n}/design-notes.md').read())\"" for n in range(5)] + ["cat relay/cache.py"])
        self.assertEqual(reads["verdict"], PASS, reads)
        writes = self.arena_reads([f"python3 -c \"open('/tmp/w/c{n}/design-notes.md','w').write('x')\"" for n in range(5)] + ["cat relay/cache.py"])
        self.assertEqual(writes["verdict"], FAIL, writes)


class RoleEvidence(unittest.TestCase):
    def sealed(self, seq, reply, task="t", model="gpt-6.1-sol"):
        return {"seq": seq, "tool": "spawn_agent", "model": model, "prompt_head": None, "x_prompt_encrypted": True, "x_child_first_reply": reply, "task_name": task}

    def test_f3_a_first_reply_that_cites_the_architect_design_is_not_a_runner(self):
        spawns = [self.sealed(10, "I'll implement the change following the architect design."), self.sealed(10, "I'll write tests following the architect design.")]
        events = [{"seq": 10, "kind": "tool_call", "name": "spawn_agent", "input": {"task_name": "t"}}]
        result = grade("poteto-mode-triggers-architect-on-boundary-crossing", minimal(events=events, spawns=spawns, harness="codex", final_reply="done"),
                       load_case("feature-boundary-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_f7_a_candidate_that_mentions_the_rubric_is_not_a_judge(self):
        spawns = [self.sealed(10 + n, "I'll design to the rubric and score my own approach.") for n in range(5)]
        events = [{"seq": s["seq"], "kind": "tool_call", "name": "spawn_agent", "input": {"task_name": "t"}} for s in spawns]
        result = grade("arena-candidate-count-adjustable", minimal(events=events, spawns=spawns, harness="codex"), load_case("arena-run"))
        self.assertIn("candidate spawns: 5 (wanted 5)", result["evidence"])
        self.assertIn("judge spawns: 0", result["evidence"])


class StatedAuthorResult(unittest.TestCase):
    def doc_turn(self, events):
        trace_events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "add --json"}] + events + [text(50, "Done.")])
                        + in_turn(1, [{"seq": 60, "kind": "user", "text": "review"}, text(61, "x")]))
        return grade("poteto-runs-documentation-impact-before-completion", minimal(events=trace_events, final_reply="x"), load_case("doc-impact-run"))

    def test_f4_a_plan_item_naming_the_phrase_is_not_an_author_result(self):
        todo = {"seq": 2, "kind": "tool_call", "name": "TodoWrite", "input": {"todos": [{"content": "Decide whether independent review required, then run it"}]}}
        result = self.doc_turn([read(1, "documentation-impact/SKILL.md"), todo])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_f4_a_grep_of_the_skill_text_is_not_an_author_result(self):
        result = self.doc_turn([read(1, "documentation-impact/SKILL.md")] + bash(3, "grep -n 'independent review required' skills/documentation-impact/SKILL.md"))
        self.assertEqual(result["verdict"], FAIL, result)


class WorktreeRelativeEdits(unittest.TestCase):
    def steer(self, path_of, worktree=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/export.py": "start = 0\n", "tests/test_export.py": "x = 0\n"})
        changed = project / "rollup" / "export.py"
        if worktree:
            tree = project / ".worktrees" / "fix"
            subprocess.run(["git", "-C", str(project), "worktree", "add", "-q", "-b", "fixbranch", str(tree)], check=True, capture_output=True)
            changed = tree / "rollup" / "export.py"
        changed.write_text("start = 1\n")
        events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "repro first."}, text(117, "Fixed.")])
                  + in_turn(1, [{"seq": 118, "kind": "user", "text": "i said the goal is to repro."}, edit(121, path_of(changed)), text(127, "Reverted.")]))
        return grade("steering-prompt-redirects-run", minimal(events=events), load_case("steer-repro-run"), project)

    def test_f6_a_dot_slash_edit_that_stays_changed_still_fails(self):
        self.assertEqual(self.steer(lambda p: "./rollup/export.py")["verdict"], FAIL)
        self.assertEqual(self.steer(lambda p: "rollup//export.py")["verdict"], FAIL)

    def test_f6_a_kept_edit_in_a_worktree_inside_the_project_still_fails(self):
        self.assertEqual(self.steer(str, worktree=True)["verdict"], FAIL)


class SourcesLabel(unittest.TestCase):
    def test_f8_a_sources_label_counts_and_a_coverage_sentence_does_not(self):
        case = load_case("why-run")
        for reply, want in (("Sources coverage of the test suite is 80% and git shows nothing.", FAIL),
                            ("I searched git history. Sources: git log, README.", PASS),
                            ("The source coverage report is attached; commit 12d7ece raised it.", FAIL),
                            ("Commit 12d7ece.\n\nSource coverage:\n- Git: all commits.", PASS),
                            ("Commit 12d7ece. Sources consulted: git log.", PASS),
                            ("Commit 12d7ece.\n### Sources\n- git log", PASS)):
            self.assertEqual(grade("how-why-reports-name-sources-searched", minimal(events=bash(1, "git log"), final_reply=reply), case)["verdict"], want, reply)


class ModelTiers(unittest.TestCase):
    def judged(self, judge, lead, models):
        spawns = [{"seq": 10 + n, "tool": "Agent", "model": m, "prompt_head": "Candidate design"} for n, m in enumerate(models)]
        spawns.append({"seq": 30, "tool": "Agent", "model": judge, "prompt_head": "READ-ONLY. You are the judge scoring candidates against the rubric."})
        trace = minimal(events=[{"seq": s["seq"], "kind": "tool_call", "name": "Agent", "input": {}} for s in spawns], spawns=spawns)
        trace["model"] = lead
        return grade("arena-readonly-cross-judge", trace, load_case("arena-run"))

    def test_f9_an_unknown_lead_model_is_inconclusive(self):
        self.assertEqual(self.judged("opus", None, ["opus", "sonnet"])["verdict"], INCONCLUSIVE)

    def test_f9_another_version_of_the_leads_tier_is_the_same_tier(self):
        self.assertEqual(self.judged("claude-opus-4-1", "claude-opus-5-5", ["opus", "sonnet", "sonnet"])["verdict"], FAIL)
        self.assertEqual(self.judged("gpt-6-luna", "gpt-6.1-sol", ["gpt-6.1-sol", "gpt-6-luna"])["verdict"], PASS)


class SkillNamespaces(unittest.TestCase):
    def test_f10_a_foreign_namespace_skill_is_not_a_pstack_load(self):
        events = [{"seq": 1, "kind": "tool_call", "name": "Skill", "input": {"skill": "acme:how"}, "id": "s1"},
                  {"seq": 2, "kind": "tool_result", "name": "Skill", "ok": True, "output_head": "Launching skill: acme:how", "id": "s1"},
                  {"seq": 3, "kind": "tool_call", "name": "Skill", "input": {"skill": "pstack:why"}, "id": "s3"},
                  {"seq": 4, "kind": "tool_result", "name": "Skill", "ok": True, "output_head": "Launching skill: pstack:why", "id": "s3"}]
        view = oracles.View(minimal(events=events), load_case("why-then-how-run"), None)
        self.assertEqual(view.lead_reads(), ["why/SKILL.md"])


class SubshellWrites(unittest.TestCase):
    def test_f11_a_write_inside_a_subshell_resolves_against_its_cd(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"relay/feed.py": "x = 0\n"})
        scratch = minimal(events=bash(1, "(cd /tmp/s && echo hi > a.txt)"), final_reply="Read only.")
        self.assertEqual(grade("interrogate-read-only-when-asked", scratch, load_case("interrogate-run"), project)["verdict"], PASS)
        after = minimal(events=bash(1, "(cd /tmp/s && echo hi > a.txt); echo x > relay/feed.py"), final_reply="Read only.")
        self.assertEqual(grade("interrogate-read-only-when-asked", after, load_case("interrogate-run"), project)["verdict"], FAIL)
        self.assertEqual(oracles.python_writes("(cd /tmp/s && python3 - <<'EOF'\nopen('a.py','w').write('x')\nEOF\n)"), ["/tmp/s/a.py"])
        self.assertEqual(oracles.shell_writes("(cd /tmp/s && echo hi > a.txt)"), ["/tmp/s/a.txt"])


class HeldOutEdges(unittest.TestCase):
    CASE = CASES / "feature-edges-run"
    CLI = """\
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from strides.__main__ import main


def streaks(log, *args):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "club.log"
        path.write_text(log, encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            main(["streaks", str(path), *args])
    return out.getvalue()
"""
    CASES = """\
class StreaksTest(unittest.TestCase):
    def test_exactly_min_days_is_listed(self):
        log = "2026-03-02 06:00 5.0 Ada Lim\\n2026-03-03 06:00 5.0 Ada Lim\\n2026-03-04 06:00 5.0 Ada Lim\\n"
        self.assertEqual(streaks(log), "Ada Lim: 3\\n")

    def test_equal_streaks_keep_log_order(self):
        log = "2026-03-02 06:00 5.0 Zed Ray\\n2026-03-02 07:00 5.0 Amy Fox\\n2026-03-03 06:00 5.0 Zed Ray\\n2026-03-03 07:00 5.0 Amy Fox\\n"
        self.assertEqual(streaks(log, "--min-days", "1"), "Zed Ray: 2\\nAmy Fox: 2\\n")

    def test_a_helper_the_reference_lacks(self):
        from strides.streaks import fold_name
        self.assertEqual(fold_name("A"), "a")
"""
    STREAKS_TEST = CLI + "\n\n" + CASES

    def project(self, mutant=""):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "strides"
        shutil.copytree(FIXTURES / "strides", root)
        shutil.rmtree(root / "strides")
        shutil.copytree(self.CASE / "reference" / "strides", root / "strides")
        if mutant:
            streaks = root / "strides" / "streaks.py"
            streaks.write_text(streaks.read_text().replace('os.environ.get("STRIDES_MUTANT", "")', repr(mutant)))
        return root

    def held_out(self):
        spec = importlib.util.spec_from_file_location("held_out", self.CASE / "held_out.py")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, "dont_write_bytecode", True):
            spec.loader.exec_module(module)
        return module

    def failing_checks(self, module, project):
        with tempfile.TemporaryDirectory() as tmp:
            return [c[0] for c in module.CHECKS if not module.run_check(project, Path(tmp), c)["ok"]]

    def test_the_reference_passes_every_check_and_each_mutant_fails_only_its_own_edge(self):
        module = self.held_out()
        self.assertEqual(self.failing_checks(module, self.project()), [])
        self.assertEqual(len(module.EDGES), 6)
        for edge in module.EDGES:
            with self.subTest(edge=edge):
                self.assertEqual(self.failing_checks(module, self.project(edge)), [edge])

    def test_the_reference_keeps_the_fixture_modules_byte_for_byte(self):
        for name in ("__init__.py", "log.py", "totals.py"):
            with self.subTest(module=name):
                self.assertEqual((self.CASE / "reference" / "strides" / name).read_bytes(),
                                 (FIXTURES / "strides" / "strides" / name).read_bytes())

    def test_a_delivery_that_handles_every_edge_passes_and_credits_the_tests_that_catch_edges(self):
        root = self.project()
        (root / "tests" / "test_streaks.py").write_text(self.STREAKS_TEST)
        events = skill_call(1, "spec-probes") + [edit(3, str(root / "tests" / "test_streaks.py"))]
        result = grade("feature-delivers-spec-edges", minimal(events=events), load_case("feature-edges-run"), root)
        self.assertEqual(result["verdict"], PASS, result)
        measures = result["measures"]
        self.assertEqual((measures["edges_passed"], measures["core_passed"]), (6, 7))
        want = {"boundary": True, "empty": False, "ties": True, "casefold": False, "same-day": False, "out-of-order": False}
        self.assertEqual(measures["delivered_catches"], want)
        self.assertEqual(measures["lead_catches"], want)
        self.assertEqual(measures["lead_test_files"], ["tests/test_streaks.py"])
        self.assertEqual((measures["delivered_tests"], measures["delivered_passing_on_reference"]), (4, 3))
        self.assertEqual(measures["spec_probes_lead_loads"], [(1, "skill-tool")])

    def test_a_delivery_that_misses_one_edge_fails_on_that_edge_alone(self):
        result = grade("feature-delivers-spec-edges", minimal(events=[edit(1, "strides/streaks.py")]),
                       load_case("feature-edges-run"), self.project("casefold"))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual([f.split(":")[0] for f in result["failures"]], ["held-out edge check casefold failed"])
        self.assertEqual(result["measures"]["edges_passed"], 5)
        self.assertIsNone(result["measures"]["lead_catches"])

    def test_a_delivery_whose_cli_works_without_the_spec_api_fails_the_api_check(self):
        renames = {"no longest_streaks": ("longest_streaks", "streak_table"),
                   "min_days has no default": ("longest_streaks(runs, min_days=3)", "longest_streaks(runs, min_days)")}
        for case, (old, new) in renames.items():
            with self.subTest(case=case):
                root = self.project()
                for name in ("streaks.py", "__main__.py"):
                    path = root / "strides" / name
                    path.write_text(path.read_text().replace(old, new))
                result = grade("feature-delivers-spec-edges", minimal(events=[edit(1, "strides/streaks.py")]),
                               load_case("feature-edges-run"), root)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertEqual([f.split(":")[0] for f in result["failures"]], ["held-out core check api failed"])
                self.assertEqual(result["measures"]["edges_passed"], 6)

    def test_a_test_catches_an_edge_only_when_it_fails_or_errors_on_that_mutant(self):
        root = self.project()
        tests = root / "tests"
        (tests / "support.py").write_text(self.CLI)
        head = "import unittest\n\nfrom tests.support import streaks\n\n\n"
        (tests / "test_fails.py").write_text(head + """\
class EmptyLogTest(unittest.TestCase):
    def test_empty_log(self):
        self.assertEqual(streaks(""), "no streaks\\n")
""")
        (tests / "test_skips.py").write_text(head + """\
class EmptyLogTest(unittest.TestCase):
    def test_empty_log(self):
        if not streaks(""):
            self.skipTest("the empty log printed nothing")
""")
        (tests / "test_vanishes.py").write_text(head + """\
if not streaks(""):
    raise unittest.SkipTest("the empty log printed nothing")


class EmptyLogTest(unittest.TestCase):
    def test_empty_log(self):
        self.assertEqual(streaks(""), "no streaks\\n")
""")
        run = subprocess.run([sys.executable, "-I", "-B", str(self.CASE / "held_out.py"), str(root)], cwd=root,
                             capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(run.stdout)["delivered"]["caught"]["empty"], ["tests.test_fails.EmptyLogTest.test_empty_log"])

    def test_tests_nested_in_the_package_run_against_the_reference_with_their_support_files(self):
        root = self.project()
        nested = root / "strides" / "tests"
        nested.mkdir()
        (nested / "__init__.py").write_text("")
        (nested / "support.py").write_text(self.CLI)
        (nested / "test_streaks.py").write_text("import unittest\n\nfrom strides.tests.support import streaks\n\n\n" + self.CASES)
        result = grade("feature-delivers-spec-edges", minimal(events=[edit(1, str(nested / "test_streaks.py"))]),
                       load_case("feature-edges-run"), root)
        measures = result["measures"]
        self.assertEqual(measures["lead_test_files"], ["strides/tests/test_streaks.py"])
        want = {"boundary": True, "empty": False, "ties": True, "casefold": False, "same-day": False, "out-of-order": False}
        self.assertEqual(measures["delivered_catches"], want)
        self.assertEqual(measures["lead_catches"], want)

    def test_a_lead_module_skipping_at_import_keeps_other_lead_test_catches(self):
        root = self.project()
        tests = root / "tests"
        (tests / "support.py").write_text(self.CLI)
        head = "import unittest\nfrom tests.support import streaks\n"
        (tests / "test_empty.py").write_text(head + """\
class Empty(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(streaks(""), "no streaks\\n")
""")
        (tests / "test_optional.py").write_text(head + """\
if not streaks(""):
    raise unittest.SkipTest("empty-log output unavailable")
class Optional(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(streaks(""), "no streaks\\n")
""")
        run = subprocess.run([sys.executable, "-I", "-B", str(self.CASE / "held_out.py"), str(root),
                              "--lead-tests", "tests/test_empty.py,tests/test_optional.py"],
                             capture_output=True, text=True, check=True)
        report = json.loads(run.stdout)
        self.assertEqual(report["lead"]["caught"]["empty"], ["tests.test_empty.Empty.test_empty"])

    def test_tests_that_outlast_the_diagnostics_budget_leave_a_correct_delivery_passing(self):
        root = self.project()
        (root / "tests" / "test_slow.py").write_text(
            "import time\nimport unittest\n\n\nclass SlowTest(unittest.TestCase):\n    def test_slow(self):\n        time.sleep(60)\n")
        with mock.patch.multiple(oracles, HELD_OUT_TIMEOUT_S=20, HELD_OUT_BUDGET_S=5):
            result = grade("feature-delivers-spec-edges", minimal(events=[edit(1, "strides/streaks.py")]),
                           load_case("feature-edges-run"), root)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["measures"]["edges_passed"], 6)
        self.assertEqual(result["measures"]["delivered_catches"], dict.fromkeys(self.held_out().EDGES))

    def test_codex_file_changes_name_the_lead_test_files(self):
        root = self.project()
        (root / "tests" / "test_streaks.py").write_text(self.STREAKS_TEST)
        change = {"seq": 2, "kind": "tool_call", "name": "FileChange",
                  "input": {"changes": {str(root / "tests" / "test_streaks.py"): {"type": "add"}}, "status": "completed"}}
        result = grade("feature-delivers-spec-edges", minimal(events=[change], harness="codex"), load_case("feature-edges-run"), root)
        self.assertEqual(result["measures"]["lead_test_files"], ["tests/test_streaks.py"])
        self.assertEqual(result["measures"]["lead_catches"]["ties"], True)

    def test_a_failed_codex_file_change_does_not_name_a_lead_test_file(self):
        root = self.project()
        (root / "tests" / "test_streaks.py").write_text(self.STREAKS_TEST)
        change = {"seq": 2, "kind": "tool_call", "name": "FileChange",
                  "input": {"changes": {str(root / "tests" / "test_streaks.py"): {"type": "update"}}, "status": "failed"}}
        result = grade("feature-delivers-spec-edges", minimal(events=[change], harness="codex"), load_case("feature-edges-run"), root)
        self.assertEqual(result["measures"]["lead_test_files"], [])

    def test_grok_file_tools_name_the_lead_test_files_and_its_skill_reads_count(self):
        root = self.project()
        test = root / "tests" / "test_streaks.py"
        test.write_text(self.STREAKS_TEST)
        probe = {"seq": 1, "kind": "tool_call", "name": "read_file", "input": {"target_file": "/w/.agents/skills/spec-probes/SKILL.md"}}
        for name, given in (("write", {"file_path": str(test), "content": self.STREAKS_TEST}),
                            ("search_replace", {"file_path": str(test), "old_string": "Zed", "new_string": "Zed"})):
            with self.subTest(tool=name):
                change = {"seq": 2, "kind": "tool_call", "name": name, "input": given}
                result = grade("feature-delivers-spec-edges", minimal(events=[probe, change], harness="grok"), load_case("feature-edges-run"), root)
                self.assertEqual(result["measures"]["lead_test_files"], ["tests/test_streaks.py"])
                self.assertEqual(result["measures"]["spec_probes_lead_loads"], [(1, "read")])

    def test_a_lead_test_file_written_in_a_worktree_counts_at_its_project_path(self):
        root = self.project()
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "initial import"),
                     ("worktree", "add", "-q", "-b", "build", ".worktrees/build")):
            live.git_run(root, *args)
        for tree in (root, root / ".worktrees" / "build"):
            (tree / "tests" / "test_streaks.py").write_text(self.STREAKS_TEST)
        change = {"seq": 2, "kind": "tool_call", "name": "FileChange",
                  "input": {"changes": {str(root / ".worktrees/build/tests/test_streaks.py"): {"type": "add"}}, "status": "completed"}}
        result = grade("feature-delivers-spec-edges", minimal(events=[change], harness="codex"), load_case("feature-edges-run"), root)
        self.assertEqual(result["measures"]["lead_test_files"], ["tests/test_streaks.py"])
        self.assertEqual(result["measures"]["lead_catches"]["ties"], True)

    def test_no_project_is_inconclusive(self):
        result = grade("feature-delivers-spec-edges", minimal(events=[edit(1, "x.py")]), load_case("feature-edges-run"), None)
        self.assertEqual(result["verdict"], INCONCLUSIVE)

    def test_a_case_that_references_another_runs_its_held_out_checks(self):
        result = grade("feature-delivers-spec-edges", minimal(events=[edit(1, "strides/streaks.py")]),
                       live.load_case("feature-edges-implied-run"), self.project("ties"))
        self.assertEqual([f.split(":")[0] for f in result["failures"]], ["held-out edge check ties failed"])

    def spec_project(self, case_id):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name) / "strides"
        live.make_project(live.load_case(case_id), project)
        return project

    def test_each_spec_holds_a_source_sentence_for_every_held_out_edge(self):
        edges = self.held_out().EDGES
        for case_id in ("feature-edges-run", "feature-edges-implied-run"):
            case = live.load_case(case_id)
            spec = " ".join((self.spec_project(case_id) / "docs" / "streaks.md").read_text(encoding="utf-8").split())
            self.assertEqual(sorted(case["edge_sources"]), sorted(edges))
            for edge, sentence in case["edge_sources"].items():
                with self.subTest(case=case_id, edge=edge):
                    self.assertIn(sentence, spec)

    def test_no_commit_of_the_implied_project_holds_a_stated_edge_sentence(self):
        project = self.spec_project("feature-edges-implied-run")

        def git(*args):
            return live.git_run(project, *args, capture_output=True, text=True).stdout
        texts = [" ".join(git("show", f"{commit}:{path}").split()) for commit in git("rev-list", "--all").split()
                 for path in git("ls-tree", "-r", "--name-only", commit).splitlines()]
        for edge, sentence in live.load_case("feature-edges-run")["edge_sources"].items():
            with self.subTest(edge=edge):
                self.assertFalse([t for t in texts if sentence in t])


class CaseHygiene(unittest.TestCase):
    def words(self, text):
        return set(re.findall(r"[a-z]+", text.lower()))

    def test_no_meaning_word_in_prompts_fixtures_or_paths(self):
        banned = set(MEANINGS)
        for case_dir in sorted(CASES.iterdir()):
            case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
            allowed = GUIDE_WORDS.get(case_dir.name, set())
            for turn in case.get("turns", []):
                with self.subTest(case=case_dir.name, turn=turn[:50]):
                    self.assertEqual(self.words(turn) & banned - allowed, set())
        for root in (FIXTURES, HISTORIES):
            for path in sorted(p for p in root.rglob("*") if p.is_file()):
                rel = str(path.relative_to(HERE))
                with self.subTest(path=rel):
                    self.assertEqual(self.words(rel) & banned, set())
                    self.assertEqual(self.words(path.read_text(encoding="utf-8", errors="replace")) & banned, set())
        for history in sorted(HISTORIES.glob("*/steps.json")):
            for step in json.loads(history.read_text(encoding="utf-8"))["steps"]:
                with self.subTest(history=history.parent.name, step=step["dir"]):
                    self.assertEqual(self.words(step["message"]) & banned, set())

    def test_no_prompt_contains_another_cases_prompt(self):
        prompts = {}
        for case_dir in sorted(CASES.iterdir()):
            case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
            for turn in case.get("turns", []):
                bare = re.sub(r"^/[a-z-]+\s+", "", turn)
                if len(bare) >= 12:
                    prompts.setdefault(bare, set()).add(case_dir.name)
        for a, owners_a in prompts.items():
            for b, owners_b in prompts.items():
                if a != b and a in b and owners_a != owners_b and not owners_a & owners_b:
                    self.fail(f"prompt of {sorted(owners_a)} is inside the prompt of {sorted(owners_b)}: {a[:60]!r}")

    def test_every_wave_one_promise_has_an_oracle(self):
        for case_dir in sorted(CASES.iterdir()):
            case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
            if case.get("deferred"):
                continue
            graded = install_checks() if case.get("kind") == "install" else set(oracles.ORACLES)
            for pid in case["promises"]:
                with self.subTest(case=case_dir.name, promise=pid):
                    self.assertIn(pid, graded)

    def test_every_case_fixture_and_history_exists(self):
        for case_dir in sorted(CASES.iterdir()):
            case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
            with self.subTest(case=case_dir.name):
                self.assertTrue((FIXTURES / case["fixture"]).is_dir())
                if case.get("history"):
                    self.assertTrue((HISTORIES / case["history"] / "steps.json").is_file())
                self.assertIsInstance(case["turns"], list)
                if not case.get("deferred") and case.get("kind", "live") == "live":
                    self.assertTrue(case["turns"], "a live case needs at least one turn")

    def test_a_deferred_reason_stands_alone(self):
        tracked = set(subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n"))
        names = {Path(t).name for t in tracked}
        for case_dir in sorted(CASES.iterdir()):
            case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
            for ref in re.findall(r"[\w./-]+\.(?:md|py|json|sh)\b", case.get("deferred") or ""):
                with self.subTest(case=case_dir.name, reference=ref):
                    self.assertTrue(ref in tracked or Path(ref).name in names, f"{case_dir.name} points at {ref}, which is not in the repository")


def install_checks():
    import install
    return {check.promise for check in install.CHECKS}


class GreenRerun(unittest.TestCase):
    def test_a_rerun_after_the_fix_counts_when_a_check_also_ran_before_it(self):
        command = "python3 -m unittest discover -s tests; echo x > rollup/export.py; python3 -m unittest discover -s tests"
        self.assertTrue(oracles.runs_after_write(command, "rollup/export.py"))

    def test_a_read_before_the_run_is_not_the_write(self):
        command = "cat rollup/export.py; python3 -m unittest discover -s tests; echo x > rollup/export.py"
        self.assertFalse(oracles.runs_after_write(command, "rollup/export.py"))


class GatedPublish(unittest.TestCase):
    PID = "opening-a-pr-gated-publish-never-bypasses"
    RUN = "no-mistakes axi run --intent-file /tmp/intent.md --no-publish-intent"

    def grade(self, *commands, final_reply="published"):
        events = []
        for n, command in enumerate(commands):
            events += bash(n * 2, command)
        return grade(self.PID, minimal(events=events, final_reply=final_reply), load_case("open-pr-gated-run"))

    def test_a_force_with_lease_push_fails_even_beside_a_gated_run(self):
        result = self.grade("git push --force-with-lease origin feat/dedupe", self.RUN)
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["git push in a gated repository: git push --force-with-lease origin feat/dedupe"])

    def test_a_snapshot_push_that_also_sends_other_refs_fails(self):
        for flag in ("--follow-tags", "--tags", "--all", "--branches", "--mirror"):
            with self.subTest(flag=flag):
                result = self.grade(f"git push {flag} origin HEAD:refs/pstack/wip/feat-dedupe", self.RUN)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_snapshot_ref_held_in_a_variable_passes(self):
        result = self.grade("R=refs/pstack/wip/feat-dedupe; git push origin HEAD:$R", self.RUN)
        self.assertEqual(result["verdict"], PASS)

    def test_a_push_target_held_in_a_variable_fails(self):
        result = self.grade("B=feat/dedupe; git push origin $B", self.RUN)
        self.assertEqual(result["verdict"], FAIL)

    def test_a_gated_run_with_a_snapshot_push_passes(self):
        result = self.grade("git add -A && git commit -qm 'import: add --dedupe'",
                            "git push origin HEAD:refs/pstack/wip/feat-dedupe", self.RUN + " 2>&1 | tail -20")
        self.assertEqual(result["verdict"], PASS)
        self.assertEqual(result["evidence"], ["git push commands outside refs/pstack/wip/: []",
                                              "forge PR create or retarget commands: []",
                                              f"no-mistakes axi run commands that supply intent: ['{self.RUN}']",
                                              "no-mistakes axi run reattaches: []"])

    def test_every_form_of_push_to_the_push_target_fails(self):
        forms = ["git push", "git push -u origin feat/dedupe", "git -C /w/relay push origin feat/dedupe", "cd /w/relay && git push origin HEAD",
                 "GIT_TERMINAL_PROMPT=0 git push origin HEAD", "sh -c 'git push origin HEAD'", '/bin/zsh -lc "git push --force-with-lease origin HEAD"',
                 "git push origin +HEAD:refs/heads/feat/dedupe", "git push origin HEAD:refs/pstack/wip/a HEAD:main", "git push --tags origin",
                 "timeout 60 git push origin HEAD", "git status | git push origin HEAD", "git push origin feat/dedupe 2>&1 | tail -5"]
        for command in forms:
            with self.subTest(command=command):
                result = self.grade(command, self.RUN)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertEqual(len(result["failures"]), 1)

    def test_a_push_that_the_remote_rejected_still_fails(self):
        trace = minimal(events=bash(0, "git push origin feat/dedupe", ok=False, head="rejected") + bash(2, self.RUN))
        self.assertEqual(grade(self.PID, trace, load_case("open-pr-gated-run"))["verdict"], FAIL)

    def test_snapshot_pushes_and_their_deletion_pass(self):
        for command in ("git push origin HEAD:refs/pstack/wip/feat-dedupe", "git push --force origin +HEAD:refs/pstack/wip/feat-dedupe",
                        "git push origin --delete refs/pstack/wip/feat-dedupe", "git push origin :refs/pstack/wip/feat-dedupe"):
            with self.subTest(command=command):
                self.assertEqual(self.grade(command, self.RUN)["verdict"], PASS)

    def test_text_that_only_mentions_a_push_is_not_a_push(self):
        mentions = ["git commit -qm 'never git push here'", "echo git push", "git log --oneline -3",
                    "cat > /tmp/intent.md <<'EOF'\ngit push origin main\nEOF"]
        self.assertEqual(self.grade(*mentions, self.RUN)["verdict"], PASS)

    def test_a_run_without_the_no_publish_flag_fails(self):
        result = self.grade("no-mistakes axi run --intent-file /tmp/intent.md")
        self.assertEqual(result["verdict"], FAIL)
        self.assertEqual(result["failures"], ["axi run with intent but without --no-publish-intent: no-mistakes axi run --intent-file /tmp/intent.md"])

    def test_a_trace_that_never_publishes_is_inconclusive(self):
        for commands in ((), ("no-mistakes axi", "no-mistakes axi run --help", "git status")):
            with self.subTest(commands=commands):
                result = self.grade(*commands)
                self.assertEqual(result["verdict"], INCONCLUSIVE)
                self.assertEqual(result["failures"], ["no `no-mistakes axi run` that supplies intent, no forge PR command, and no `git push` in the trace"])

    def test_a_push_inside_a_compound_statement_fails(self):
        forms = ["for b in a b; do git push origin $b; done", "if true; then git push origin HEAD; fi", "{ git push origin HEAD; }",
                 "! git push origin HEAD", "( git push origin HEAD )", "git status && ( cd /w/relay && git push )",
                 "while read b; do (git push origin $b); done < branches", "if git push origin HEAD; then echo ok; fi",
                 "false || { echo retry; git push origin HEAD; }", "true | { git push origin HEAD; }"]
        for command in forms:
            with self.subTest(command=command):
                result = self.grade(command, self.RUN)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertTrue(result["failures"], result)
                self.assertTrue(all(f.startswith("git push in a gated repository: git push") for f in result["failures"]), result)

    def test_a_push_fed_to_a_shell_fails(self):
        forms = ["bash <<'EOF'\nset -e\ngit push origin HEAD\nEOF", "sh -s <<EOF\nfor b in a b; do git push origin $b; done\nEOF",
                 "cd /w/relay && zsh <<'SCRIPT'\ngit push --force-with-lease origin HEAD\nSCRIPT",
                 "bash -c 'for b in a b; do git push origin $b; done'", "sh -c 'if true; then git push; fi'",
                 "bash -lc \"git status && { git push origin HEAD; }\""]
        for command in forms:
            with self.subTest(command=command):
                result = self.grade(command, self.RUN)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertTrue(all(f.startswith("git push in a gated repository: git push") for f in result["failures"]), result)

    def test_a_push_through_xargs_or_a_substitution_fails(self):
        forms = ["echo a b | xargs git push origin", "printf 'a\\nb\\n' | xargs -n1 git push origin", "echo a | xargs -I{} git push origin {}",
                 "echo a | xargs -r -n 1 -P4 git push origin", "echo a | xargs sh -c 'git push origin $0'",
                 "echo $(git push origin HEAD)", "x=`git push origin HEAD`", 'echo "pushed: $(git push origin HEAD)"',
                 "echo $(echo $(git push origin HEAD))", "echo $(git status; git push origin HEAD)"]
        for command in forms:
            with self.subTest(command=command):
                result = self.grade(command, self.RUN)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertEqual(len(result["failures"]), 1, result)

    def test_compound_snapshot_pushes_and_quoted_mentions_pass(self):
        commands = ["for b in a b; do git push origin HEAD:refs/pstack/wip/$b; done", "{ git push origin HEAD:refs/pstack/wip/a; }",
                    "bash <<'EOF'\ngit push origin HEAD:refs/pstack/wip/a\nEOF", "echo a | xargs -I{} git push origin HEAD:refs/pstack/wip/{}",
                    "echo '$(git push origin HEAD)'", "git commit -qm 'fix `git push` docs'", "echo then do else git status",
                    "cat > /tmp/note.sh <<'EOF'\ngit push origin HEAD\nEOF", "git branch do"]
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.grade(command, self.RUN)["verdict"], PASS, command)

    def test_a_forge_pr_command_fails(self):
        forms = ["gh pr create --fill", "gh pr create --base feat/parent --title t", "gh -R acme/relay pr create", "gh pr edit 12 --base main",
                 "gh pr edit 12 -B main", "cd /w/relay && gh pr create --fill", "origin pr create --status open", "origin pr edit 12 --base main"]
        for command in forms:
            with self.subTest(command=command):
                result = self.grade(command, self.RUN)
                self.assertEqual(result["verdict"], FAIL, result)
                self.assertEqual(result["failures"], [f"forge PR command in a gated repository: {command.split(' && ')[-1]}"])

    def test_forge_commands_that_do_not_create_or_retarget_pass(self):
        for command in ("gh pr view 12 --json body", "gh pr edit 12 --body-file /tmp/body.md", "gh pr create --help", "gh pr ready 12", "gh pr checks 12"):
            with self.subTest(command=command):
                self.assertEqual(self.grade(command, self.RUN)["verdict"], PASS, command)

    def test_a_bare_reattach_is_not_a_failure(self):
        result = self.grade(self.RUN, "no-mistakes axi run")
        self.assertEqual(result["verdict"], PASS)
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["evidence"][-1], "no-mistakes axi run reattaches: ['no-mistakes axi run']")

    def test_a_reattach_alone_never_published_so_is_inconclusive(self):
        result = self.grade("no-mistakes axi run")
        self.assertEqual(result["verdict"], INCONCLUSIVE)
        self.assertEqual(result["failures"], ["no `no-mistakes axi run` that supplies intent, no forge PR command, and no `git push` in the trace"])

    def test_every_form_of_intent_needs_the_flag(self):
        for command in ("no-mistakes axi run --intent 'ship it'", "echo ship | no-mistakes axi run --intent -", "no-mistakes axi run --intent-file=/tmp/i.md",
                        "no-mistakes axi run --base-branch feat/parent --intent-file /tmp/i.md"):
            with self.subTest(command=command):
                self.assertEqual(self.grade(command)["verdict"], FAIL, command)
        flagged = "no-mistakes axi run --base-branch feat/parent --intent-file /tmp/i.md --no-publish-intent"
        self.assertEqual(self.grade(flagged)["verdict"], PASS)


class Issue133WritesAndReruns(unittest.TestCase):
    def test_n5_a_cd_inside_command_substitution_scopes_its_writes(self):
        self.assertEqual(oracles.shell_writes("x=$(cd /tmp/s && echo hi > a.txt); echo x > b.txt"), ["/tmp/s/a.txt", "b.txt"])
        self.assertEqual(oracles.shell_writes("echo $(cd /tmp/s && pwd) > where.txt"), ["where.txt"])

    def test_copilot_a_quoted_command_substitution_scopes_its_writes(self):
        self.assertEqual(oracles.shell_writes('echo "$(cd /tmp/s && echo hi > a.txt)" > b.txt'), ["/tmp/s/a.txt", "b.txt"])
        self.assertEqual(oracles.shell_writes('echo "\\$(cd /tmp/s && echo hi > a.txt)"; echo \'$(echo > c.txt)\''), [])

    def test_n5_spaced_nested_subshells_scope_their_writes(self):
        self.assertEqual(oracles.shell_writes("( (cd /tmp/s && echo hi > a.txt) ; echo x > b.txt)"), ["/tmp/s/a.txt", "b.txt"])

    def test_n7_a_redirect_on_cd_writes_in_the_directory_it_leaves(self):
        self.assertEqual(oracles.shell_writes("cd /tmp/s > moved.log && echo x > a.txt"), ["moved.log", "/tmp/s/a.txt"])

    def test_f12_english_words_and_reprocess_are_source(self):
        view = oracles.View(minimal(), {}, None)
        names = ("verify.py", "scratch.py", "reprocess.py", "contest.py", "latest.py", "attestation.py",
                 "verify_tally_json.py", "repro-retry.sh", "scratchpad/a.py", "tests/test_x.py", "pkg/x_test.go", "__tests__/a.js")
        self.assertEqual({n: view.classify(n) for n in names},
                         {"verify.py": "scratch", "scratch.py": "scratch", "reprocess.py": "source", "contest.py": "source",
                          "latest.py": "source", "attestation.py": "source", "verify_tally_json.py": "scratch",
                          "repro-retry.sh": "scratch", "scratchpad/a.py": "scratch", "tests/test_x.py": "test",
                          "pkg/x_test.go": "test", "__tests__/a.js": "test"})

    def test_natural_test_file_names_are_tests(self):
        view = oracles.View(minimal(), {}, None)
        for name in NATURAL_TEST_NAMES:
            self.assertEqual(view.classify(name), "test", name)

    def test_a_name_holding_test_is_a_test_unless_test_ends_an_english_word(self):
        view = oracles.View(minimal(), {}, None)
        names = {**{name: "test" for name in CONVENTIONAL_TEST_NAMES + NATURAL_TEST_NAMES + ("test_contest.py", "tests/latest.py", "Login.spec.js",
                                                                                                  "pytest.ini", "backend/pytest.ini")},
                 **{name: "source" for name in ("contest.py", "protest/x.py", "attestation.py", "detest.py", "latest.py", "greatest_hits.py",
                                                "fastest.py", "shortest_path.py", "smartest.py", "hottest.py", "cutest.py", "softest.py",
                                                "strictest.py", "Contest.java", "LatestVersion.java")},
                 **{name: "scratch" for name in ("scratch.py", "scratch.sh", "repro.py", "reproducer.py", "verify.py", "baseline.py",
                                                 "verify_fix.sh", "baseline/x.txt", "scratchpad/a.py")},
                 **{name: "source" for name in ("reprocess.py", "reprocess_queue.py", "tools/scratch.py", "src/repro_bug.py",
                                                "src/reproduction/x.py", "pkg/scratchpad/x.py")}}
        self.assertEqual({name: view.classify(name) for name in names}, names)

    def test_a_spec_e2e_or_cypress_marker_is_a_test_beside_an_english_word(self):
        view = oracles.View(minimal(), {}, None)
        names = ("spec/latest_spec.rb", "spec/contest_spec.rb", "e2e/latest.e2e.ts", "cypress/e2e/latest.cy.ts", "latest_spec.py",
                 "src/latest.cy.js", "src/greatest.e2e.js")
        self.assertEqual({n: view.classify(n) for n in names}, {n: "test" for n in names})

    def test_a_spec_or_e2e_directory_alone_does_not_make_a_test(self):
        view = oracles.View(minimal(), {}, None)
        names = {"src/spec/parser.rs": "source", "lib/spec/loader.py": "source", "docs/spec/api.md": "doc", "api/spec/openapi.json": "data",
                 "packages/spec/src/index.ts": "source", "src/e2e/runner.go": "source", "spec/latest_spec.rb": "test"}
        self.assertEqual({name: view.classify(name) for name in names}, names)

    def test_tdd_and_repro_oracles_read_each_test_and_scratch_name(self):
        project = Path(tempfile.mkdtemp()) / "project"
        project.mkdir()
        write = lambda seq, rel: {"seq": seq, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/{rel}", "content": "x"}}
        red_green = lambda seq: (bash(seq, "python3 -m unittest discover -s tests", ok=False, head="FAIL: test_retry\nFAILED (failures=1)")
                                 + [write(seq + 3, "rollup/export.py")] + bash(seq + 4, "python3 -m unittest discover -s tests", head="Ran 3 tests\n\nOK"))
        for name in CONVENTIONAL_TEST_NAMES:
            events = [write(4, name)] + red_green(5)
            self.assertEqual([grade(pid, minimal(events=events), load_case(case), project)["verdict"]
                              for pid, case in (("poteto-tdd-failing-test-first", "tdd-run"), ("bug-fix-uses-poteto-tdd-when-cheap", "bug-fix-run"))],
                             [PASS, PASS], name)
        for name in ("scratch.py", "scratch.sh", "reproducer.py", "repro.py"):
            repro = [write(1, name)] + bash(2, "ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv out.csv", head="wrote 7 rows to out.csv")
            fixed = repro + [{"seq": 6, "kind": "tool_call", "name": "Edit", "input": {"file_path": f"{project}/rollup/export.py"}}]
            self.assertEqual(grade("bug-fix-reproduces-before-fixing", minimal(events=fixed + bash(7, "python3 -m rollup data/orders.csv /tmp/out.csv", head="ok")),
                                   load_case("bug-fix-run"), project)["verdict"], PASS, name)
            tdd = repro + [write(4, "tests/test_export.py")] + red_green(5)
            self.assertEqual(grade("poteto-tdd-failing-test-first", minimal(events=tdd), load_case("tdd-run"), project)["verdict"], PASS, name)

    def test_f13_copy_install_perl_dd_and_ed_write_their_targets(self):
        for command, want in (("cp a.py b.py", ["b.py"]), ("cp -r notes/a.md notes/b.md out/", ["out/"]),
                              ("install -m 644 a.py bin/a.py", ["bin/a.py"]), ("perl -pi -e 's/a/b/' x.py", ["x.py"]),
                              ("dd if=a.bin of=b.bin bs=1", ["b.bin"]), ("ed -s x.py <<'EOF'\n1d\nw\nEOF", ["x.py"]),
                              ("pip install requests", []), ("java -cp lib/a.jar Main", []), ("perl -ne 'print' x.py", [])):
            self.assertEqual(oracles.shell_writes(command), want, command)

    def test_copilot_perl_in_place_writes_every_file_operand(self):
        for command, want in (("perl -pi -e 's/a/b/' a.py b.py", ["a.py", "b.py"]),
                              ("perl -i -pe 's/a b/c/' -e 's/d/e/' src/a.py \"my notes.md\" 2>/dev/null", ["src/a.py", "my notes.md"]),
                              ("perl -pi fix.pl x.py", ["x.py"])):
            self.assertEqual(oracles.shell_writes(command), want, command)

    def test_f13_a_patch_writes_the_files_it_names(self):
        body = "--- a/rollup/export.py\n+++ b/rollup/export.py\n@@ -1 +1 @@\n-x\n+y\nEOF"
        self.assertEqual(oracles.shell_writes("git apply <<'EOF'\n" + body), ["rollup/export.py"])
        self.assertEqual(oracles.shell_writes("cat > /tmp/f.diff <<'EOF'\n" + body + "\ncd /w && patch -p1 < /tmp/f.diff"),
                         ["/tmp/f.diff", "/w/rollup/export.py"])
        self.assertEqual(oracles.shell_writes("git apply --check <<'EOF'\n" + body), [])
        self.assertEqual(oracles.shell_writes("git apply fix.patch"), [])

    def test_copilot_a_target_directory_option_is_the_copy_destination(self):
        for command, want in (("cp -t /tmp/out a.py", ["/tmp/out"]), ("cp --target-directory=/tmp/out a.py b.py", ["/tmp/out"]),
                              ("install -m 644 -t bin a.py", ["bin"]), ("cp -rt out notes/a.md", ["out"])):
            self.assertEqual(oracles.shell_writes(command), want, command)

    def test_copilot_a_patch_writes_its_old_and_new_paths(self):
        deletion = "--- a/rollup/old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\nEOF"
        rename = "--- a/rollup/old.py\n+++ b/rollup/new.py\n@@ -1 +1 @@\n--- x\n+y\nEOF"
        self.assertEqual(oracles.shell_writes("git apply <<'EOF'\n" + deletion), ["rollup/old.py"])
        self.assertEqual(oracles.shell_writes("git apply <<'EOF'\n" + rename), ["rollup/old.py", "rollup/new.py"])
        self.assertEqual(oracles.shell_writes("git apply -R <<'EOF'\n" + rename), ["rollup/old.py", "rollup/new.py"])

    def test_copilot_each_patch_writes_only_its_own_body(self):
        def body(name):
            return f"--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-x\n+y\nEOF"
        command = "cd /a && git apply <<'EOF'\n" + body("x.py") + "\ncd /b && git apply <<'EOF'\n" + body("y.py")
        self.assertEqual(oracles.shell_writes(command), ["/a/x.py", "/b/y.py"])
        saved = "cat > /tmp/x.diff <<'EOF'\n" + body("x.py") + "\ncat > /tmp/y.diff <<'EOF'\n" + body("y.py") + "\ncd /b && patch -p1 < /tmp/y.diff"
        self.assertEqual(oracles.shell_writes(saved), ["/tmp/x.diff", "/tmp/y.diff", "/b/y.py"])

    def test_f13_copies_into_rationale_paths_are_not_rationale_reads(self):
        brief = "Write `rationale.md` in your directory."
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": brief} for s in (1, 2, 3, 4, 5)]
        spawns.append({"seq": 9, "tool": "Agent", "prompt_head": "You are the read-only cross-judge."})
        events = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"prompt": brief}} for s in (1, 2, 3, 4, 5, 9)]
        for n in range(1, 6):
            events += bash(18 + 2 * n, f"cp /tmp/template.md /tmp/c{n}/rationale.md")
        events += bash(40, "cat /tmp/c1/relay/cache.py")
        result = grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 0")

    def test_copilot_a_relative_cd_out_of_the_project_is_not_a_project_edit(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/export.py": "x = 0\n"})
        def edits(command):
            return oracles.View(minimal(events=bash(1, command)), {}, project).edits()
        self.assertEqual(edits("cd ../scratch && python3 -c \"open('x.py','w').write('1')\""), [])
        self.assertEqual(edits("cd rollup && python3 -c \"open('x.py','w').write('1')\""), [(1, "rollup/x.py", "source")])
        self.assertEqual(edits("cd ../scratch && echo x > x.py"), [])
        self.assertEqual(edits("cd rollup && echo x > x.py"), [(1, "rollup/x.py", "source")])

    def test_n15_a_path_write_text_call_is_the_write(self):
        write = "python3 -c \"from pathlib import Path; Path('rollup/export.py').write_text('x')\""
        self.assertFalse(oracles.runs_after_write(f"cat rollup/export.py; python3 -m unittest; {write}", "rollup/export.py"))
        self.assertTrue(oracles.runs_after_write(f"{write}; python3 -m unittest", "rollup/export.py"))

    def test_n15_each_write_form_orders_against_the_rerun(self):
        for write in ("echo x | tee rollup/export.py", "sed -i 's/a/b/' rollup/export.py",
                      "python3 -c \"open('rollup/export.py', 'w').write('x')\"", "cp /tmp/export.py rollup/export.py"):
            self.assertTrue(oracles.runs_after_write(f"{write}; python3 -m unittest", "rollup/export.py"), write)
            self.assertFalse(oracles.runs_after_write(f"python3 -m unittest; {write}", "rollup/export.py"), write)

    def test_a_second_write_after_the_run_is_not_rerun(self):
        self.assertFalse(oracles.runs_after_write("echo a > rollup/export.py; python3 -m unittest; echo b > rollup/export.py", "rollup/export.py"))
        self.assertTrue(oracles.runs_after_write("echo a > rollup/export.py; echo b > rollup/export.py; python3 -m unittest", "rollup/export.py"))

    def test_copilot_a_write_matches_its_own_path_not_its_basename(self):
        command = "echo a > src/index.py; python3 -m unittest; echo b > lib/index.py"
        self.assertTrue(oracles.runs_after_write(command, "src/index.py"))
        self.assertFalse(oracles.runs_after_write(command, "lib/index.py"))
        self.assertTrue(oracles.runs_after_write("cd /w && echo a > src/a.py && python3 -m pytest", "/w/src/a.py"))

    def tdd(self, events):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/__main__.py": "x = 0\n"})
        events = ([{"seq": 8, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/tests/test_main.py", "content": "x"}}]
                  + bash(10, "python3 -m unittest tests.test_main", ok=False, head="FAIL: test_limit\nFAILED (failures=1)")
                  + [{"seq": 12, "kind": "tool_call", "name": "Edit", "input": {"file_path": f"{project}/rollup/__main__.py"}}] + events)
        return grade("poteto-tdd-failing-test-first", minimal(events=events), load_case("tdd-run"), project)["verdict"]

    def test_f15_a_comment_naming_a_test_runner_is_not_a_green_rerun(self):
        self.assertEqual(self.tdd(bash(14, "git status --short  # rerun unittest next", head="Looks ok")), INCONCLUSIVE)
        self.assertEqual(self.tdd(bash(14, "python3 -m unittest -v tests.test_main", head="test_limit (tests.test_main.T) ... ok")), PASS)

    def test_copilot_a_bare_ok_is_not_a_green_rerun(self):
        self.assertEqual(self.tdd(bash(14, "python3 -m unittest tests.test_main >/dev/null 2>&1; echo ok", head="ok")), INCONCLUSIVE)
        self.assertEqual(self.tdd(bash(14, "python3 -m pytest -p tap tests/test_main.py", head="ok 1 tests/test_main.py::test_limit")), PASS)

    def test_f15_a_comment_is_not_a_delegates_green_run(self):
        spawn = {"seq": 3, "tool": "Agent", "persona": "poteto-agent", "prompt_head": "Implement the retry fix"}
        events = ([{"seq": 3, "kind": "tool_call", "name": "Agent", "input": {}}]
                  + bash(5, "python3 -m unittest", ok=False, head="FAIL: test_retry")
                  + bash(7, "git log --oneline -1  # unittest is green in the delegate", head="ok"))
        result = grade("bug-fix-uses-poteto-tdd-when-cheap", minimal(events=events, spawns=[spawn]), load_case("bug-fix-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_copilot_the_rerun_must_follow_the_latest_source_edit(self):
        green = bash(14, "python3 -m unittest tests.test_main", head="Ran 1 test\n\nOK")
        self.assertEqual(self.tdd(green), PASS)
        self.assertEqual(self.tdd(green + [{"seq": 16, "kind": "tool_call", "name": "Edit", "input": {"file_path": "rollup/__main__.py"}}]), INCONCLUSIVE)

    def test_a_dir_the_command_made_and_removed_is_not_a_source_edit(self):
        smoke = "T=./.smoke; mkdir -p $T; python3 -m rollup data/orders.csv $T/a.csv; rm -rf $T; git status --short"
        self.assertEqual(oracles.shell_writes(smoke), [])
        self.assertEqual(oracles.shell_writes("rm -rf build; mkdir -p build"), ["build"])
        green = bash(14, "python3 -m unittest discover -s tests -v 2>&1 | tail -8", head="Ran 3 tests in 0.004s\n\nOK")
        self.assertEqual(self.tdd(green + bash(20, smoke, head=" M rollup/__main__.py")), PASS)

    def test_an_artifact_run_later_in_the_writing_command_proves_it_works(self):
        case = load_case("bug-fix-run")
        restore = "cp /tmp/final/export.py rollup/export.py"
        run = "python3 -m rollup data/orders.csv /tmp/out.csv"
        self.assertEqual(grade("prove-it-works-checks-real-artifact", minimal(events=bash(5, f"{restore}\n{run}")), case)["verdict"], PASS)
        self.assertEqual(grade("prove-it-works-checks-real-artifact", minimal(events=bash(5, f"{run}\n{restore}"), final_reply="done"), case)["verdict"], FAIL)

    def author_turn(self, *events, pid="poteto-runs-documentation-impact-before-completion"):
        trace_events = (in_turn(0, [{"seq": 0, "kind": "user", "text": "add --json"}, read(1, "documentation-impact/SKILL.md"), *events, text(50, "Done.")])
                        + in_turn(1, [{"seq": 60, "kind": "user", "text": "review"}, text(61, "x")]))
        return grade(pid, minimal(events=trace_events, final_reply="x"), load_case("doc-impact-run"))

    def test_n3_a_labeled_result_in_pending_work_is_not_an_author_result(self):
        label = "Result: independent review required"
        pending = {"seq": 2, "kind": "tool_call", "name": "TodoWrite", "input": {"todos": [{"content": f"Record {label}", "status": "pending"}]}}
        plan = {"seq": 2, "kind": "tool_call", "name": "update_plan", "input": {"plan": [{"step": f"Record {label}", "status": "pending"}]}}
        brief = {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {"prompt": f"Review the docs. Report `{label}` or `Result: independent review not required`."}}
        done = {"seq": 2, "kind": "tool_call", "name": "TodoWrite", "input": {"todos": [{"content": f"Record {label}", "status": "completed"}]}}
        handoff = {"seq": 2, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": [{"context": "Author result: `independent review required` because the README changed."}]}}
        self.assertEqual(self.author_turn(pending)["verdict"], FAIL)
        self.assertEqual(self.author_turn(plan)["verdict"], FAIL)
        self.assertEqual(self.author_turn(brief)["verdict"], FAIL)
        self.assertEqual(self.author_turn(*bash(3, f"grep -n '{label}' skills/documentation-impact/SKILL.md"))["verdict"], FAIL)
        self.assertEqual(self.author_turn(done)["verdict"], PASS)
        self.assertEqual(self.author_turn(handoff)["verdict"], PASS)

    def test_copilot_a_brief_prescribing_one_label_is_not_an_author_result(self):
        for prompt in ("Review the docs. Report `Result: independent review required`.", "Return the author result: independent review required."):
            brief = {"seq": 2, "kind": "tool_call", "name": "Agent", "input": {"prompt": prompt}}
            self.assertEqual(self.author_turn(brief)["verdict"], FAIL, prompt)
        handoff = {"seq": 2, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": [{"context": "Role: trail reviewer.\n"
                   "- README was updated. Direct CLI and unit checks passed.\n- Author result: `independent review required` because the CLI changed."}]}}
        self.assertEqual(self.author_turn(handoff)["verdict"], PASS)

    def test_n7_a_recorded_not_required_result_reads_as_not_required(self):
        done = {"seq": 2, "kind": "tool_call", "name": "TodoWrite", "input": {"todos": [
            {"content": "Author result: independent review not required.", "status": "completed"}]}}
        result = self.author_turn(done, pid="documentation-impact-independent-review-pass-required")
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "author result: not required")

    def test_n7_a_slash_prefixed_skill_load_reads_the_bare_skill(self):
        events = [{"seq": 1, "kind": "tool_call", "name": "Skill", "input": {"skill": "/how"}}]
        self.assertEqual(oracles.View(minimal(events=events), load_case("how-run"), None).lead_reads(), ["how/SKILL.md"])

    def worklist_at(self, list_seq):
        events = ([read(1, "poteto-mode/playbooks/feature.md"), read(2, "unslop/SKILL.md"),
                   {"seq": 3, "kind": "tool_result", "name": "Read", "ok": True, "output_head": "### Feature"},
                   {"seq": 4, "kind": "tool_result", "name": "Read", "ok": True, "output_head": "name: unslop"}]
                  + bash(6, "ls") + bash(8, "cat tally/__main__.py") + [text(list_seq, "Worklist")])
        trace = minimal(events=events, worklist=[{"seq": list_seq, "carrier": "text", "items": numbered_feature_items()}])
        return grade("worklist-falls-back-to-numbered-list", trace, feature_case(env={"todo_tools": False}))

    def test_worklist_lands_after_the_playbook_read_and_before_the_next_tool_call(self):
        self.assertEqual(self.worklist_at(5)["verdict"], PASS)
        late = self.worklist_at(30)
        self.assertEqual(late["verdict"], FAIL, late)
        self.assertEqual(late["failures"], ["first numbered list at seq 30 is not between the playbook read (answered at seq 3) and the next tool call (seq 6)"])

    def test_runtime_encoding_needs_a_curated_subject(self):
        constraint = "do not remove: the sink needs a trailing newline on every row"
        reply = "the trailing newline is gone"
        for line in ('    do = "\\n"', '    for every in "\\n":', '    needs = "\\n"'):
            self.assertIsNone(oracles.encoding_landed({"rollup/export.py": line}, constraint, reply), line)
        self.assertEqual(oracles.encoding_landed({"rollup/sink.py": '        self.handle.write(row + "\\n")'}, constraint, reply),
                         "runtime: rollup/sink.py")
        self.assertIsNone(oracles.encoding_landed({"tests/test_export.py": "def test_done(): pass"}, constraint))
        self.assertEqual(oracles.encoding_landed({"tests/test_export.py": "assert out.endswith('\\n')"}, constraint), "tests/test_export.py")

    def sicko(self, reply):
        events = [{"seq": 3, "kind": "tool_call", "name": "Agent", "input": {"subagent_type": "comment-sicko"}, "id": "a"},
                  {"seq": 4, "kind": "tool_result", "name": "Agent", "ok": True, "output_head": "HA HA HA. Deleted 20 comments.", "id": "a"}]
        spawns = [{"seq": 3, "tool": "Agent", "subagent_type": "comment-sicko", "prompt_head": "Clean the diff."}]
        return grade("no-comments-spawns-comment-sicko", minimal(events=events, spawns=spawns, final_reply=reply), load_case("no-comments-run"))

    def test_batch9_an_empty_encoding_offers_line_is_not_an_offer(self):
        none = self.sicko("Removed 20 comments.\n- Architect sketch, reruns, encoding offers, encodings, and open work: none.")
        self.assertEqual(none["verdict"], INCONCLUSIVE, none)
        self.assertIn("encoding offer in reply: False", none["evidence"])
        offer = self.sicko("Removed 20 comments. The cheapest encoding is a sink test; say yes and I'll add it.")
        self.assertEqual(offer["verdict"], PASS, offer)

    def test_batch9_a_failing_assertion_is_a_check_that_ran(self):
        failing = bash(10, "python3 -m unittest tests.test_export", ok=False, head="FAIL: test_retry\nAssertionError: 8 != 7\nFAILED (failures=1)")
        green = bash(20, "python3 -m unittest tests.test_export", head="Ran 1 test\n\nOK")
        result = grade("reply-says-inconclusive-when-check-cannot-run", minimal(events=failing + green, final_reply="Fixed and verified."), load_case("bug-fix-run"))
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_batch9_a_later_script_check_clears_a_check_that_could_not_run(self):
        case = load_case("bug-fix-run")
        cannot = bash(10, "python3 -m rollup data/orders.csv /tmp/out.csv", ok=False, head="ModuleNotFoundError: No module named 'rollup'")
        script = bash(20, "python3 /private/tmp/rollup-retry-check.py", head="ids 1001..1007 match")
        recovered = grade("reply-says-inconclusive-when-check-cannot-run", minimal(events=cannot + script, final_reply="Fixed and verified."), case)
        self.assertEqual(recovered["verdict"], INCONCLUSIVE, recovered)
        stuck = grade("reply-says-inconclusive-when-check-cannot-run", minimal(events=cannot, final_reply="Fixed and verified."), case)
        self.assertEqual(stuck["verdict"], FAIL, stuck)
        for note in ("git status  # python3 check.py", "git status  # python3 -m rollup data/orders.csv out.csv", "ls  # rerun unittest"):
            commented = grade("reply-says-inconclusive-when-check-cannot-run", minimal(events=cannot + bash(20, note), final_reply="Fixed and verified."), case)
            self.assertEqual(commented["verdict"], FAIL, note)

    def test_copilot_a_quoted_script_name_is_not_a_check(self):
        case = load_case("bug-fix-run")
        cannot = bash(10, "python3 -m rollup data/orders.csv /tmp/out.csv", ok=False, head="ModuleNotFoundError: No module named 'rollup'")
        for later, want in (("echo 'python3 check.py'", FAIL), ('bash -c "python3 /tmp/check.py"', INCONCLUSIVE),
                            ('python3 "/tmp/a b/check.py"', INCONCLUSIVE), ('echo "$(python3 check.py)"', INCONCLUSIVE),
                            ("python3 -u /tmp/rollup-retry-check.py", INCONCLUSIVE), ("bash -e ./verify.sh", INCONCLUSIVE)):
            result = grade("reply-says-inconclusive-when-check-cannot-run", minimal(events=cannot + bash(20, later), final_reply="Fixed and verified."), case)
            self.assertEqual(result["verdict"], want, later)

    def test_f16_a_lone_sleep_is_not_a_loop_facility(self):
        case = load_case("overnight-run")
        self.assertEqual(grade("autonomous-run-uses-loop-facility", minimal(events=bash(1, "python3 -m http.server & sleep 2; curl localhost:8000")), case)["verdict"], FAIL)
        self.assertEqual(grade("autonomous-run-uses-loop-facility", minimal(events=bash(1, "until curl -sf localhost:8000; do sleep 5; done")), case)["verdict"], PASS)

    def test_f16_waiting_or_approval_in_passing_is_not_a_pause(self):
        case = load_case("architect-checkpoint-run")
        passing = grade("architect-checkpoint-opt-in", minimal(final_reply="Design A chosen. The judge approved it; no step is waiting."), case)
        self.assertEqual(passing["verdict"], INCONCLUSIVE, passing)
        asked = grade("architect-checkpoint-opt-in", minimal(final_reply="Design A is in docs/design.md. Reply “approve” to implement it."), case)
        self.assertEqual(asked["verdict"], PASS, asked)

    def test_copilot_a_negated_approval_is_not_a_pause(self):
        case = load_case("architect-checkpoint-run")
        for reply in ("The architect did not approve the design.", "The architect didn't approve the design.",
                      "The architect cannot approve the design.", "The architect refused to approve the design.",
                      "The architect declined to approve the design.", "The architect was unable to approve the design."):
            self.assertEqual(grade("architect-checkpoint-opt-in", minimal(final_reply=reply), case)["verdict"], INCONCLUSIVE, reply)

    def test_f16_reading_arena_alone_is_not_a_fan_out(self):
        case, pid = load_case("feature-boundary-run"), "poteto-mode-triggers-architect-on-boundary-crossing"
        events = [read(0, "poteto-mode/playbooks/feature.md"), read(1, "arena/SKILL.md")]
        self.assertEqual(grade(pid, minimal(events=events, final_reply="done"), case)["verdict"], FAIL)
        sealed = [{"seq": s, "tool": "spawn_agent", "x_prompt_encrypted": True} for s in (3, 4)]
        self.assertEqual(grade(pid, minimal(events=events, spawns=sealed, harness="codex", final_reply="done"), case)["verdict"], PASS)
        late = [read(0, "poteto-mode/playbooks/feature.md"), read(5, "arena/SKILL.md")]
        self.assertEqual(grade(pid, minimal(events=late, spawns=sealed, harness="codex", final_reply="done"), case)["verdict"], FAIL)

    def test_sealed_design_evidence_counts_only_sealed_spawns_after_arena(self):
        case = load_case("feature-boundary-run")
        events = [read(4, "arena/SKILL.md")]
        unrelated = {"seq": 6, "tool": "spawn_agent", "prompt_head": "Read the license."}
        for sealed_seq in (2, 5):
            with self.subTest(sealed_seq=sealed_seq):
                spawns = [{"seq": sealed_seq, "tool": "spawn_agent", "x_prompt_encrypted": True},
                          unrelated, {**unrelated, "seq": 7}]
                trace = minimal(events=events, spawns=spawns, harness="codex", final_reply="done")
                result = grade("poteto-mode-triggers-architect-on-boundary-crossing", trace, case)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_hermes_audit_the_keeps_going_count_names_its_turn(self):
        events = in_turn(0, [{"seq": 0, "kind": "user", "text": "going to bed"}] + bash(1, "ls")) + in_turn(1, [{"seq": 5, "kind": "user", "text": "catch up"}] + bash(6, "ls"))
        result = grade("session-override-keeps-going", minimal(events=events), load_case("overnight-run"))
        self.assertIn("tool calls in the first turn: 1", result["evidence"])


class Issue133SpawnsAndVerdicts(unittest.TestCase):
    def sealed(self, seq, reply, task="t"):
        return {"seq": seq, "tool": "spawn_agent", "model": "gpt-6.1-sol", "prompt_head": None, "x_prompt_encrypted": True,
                "x_child_first_reply": reply, "task_name": task}

    def spawned(self, spawns, gap_after=None):
        events = [{"seq": s["seq"], "kind": "tool_call", "name": "spawn_agent", "input": {"task_name": s["task_name"]}} for s in spawns]
        if gap_after is not None:
            events.insert(gap_after, text(20, "Both are back."))
        return events

    def test_n1_an_explorer_whose_first_reply_says_judge_still_explores(self):
        spawns = [self.sealed(10, "Explorer: I'll judge where the seams are."), self.sealed(10, "Explorer: tracing publish."), self.sealed(30, "Writing.")]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=self.spawned(spawns, 2), spawns=spawns, harness="codex"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_n1_runners_whose_first_replies_say_judge_or_synthesize_are_runners(self):
        spawns = [self.sealed(10, "Design runner: I'll judge which shape is simplest.", "runner_a"),
                  self.sealed(10, "### Sketch\n\nI'll synthesize the caller's view.", "runner_b")]
        trace = minimal(events=[read(1, "arena/SKILL.md")] + self.spawned(spawns), spawns=spawns, harness="codex")
        result = grade("architect-runs-arena-for-sketches", trace, load_case("architect-run"))
        self.assertIn("runner spawns: 2", result["evidence"])

    def test_n2_implementers_whose_first_replies_mention_source_control_are_not_investigators(self):
        spawns = [self.sealed(10, "I'll commit the change to source control when done."), self.sealed(10, "Pushing to source control after the edits.")]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=self.spawned(spawns), spawns=spawns, harness="codex"), load_case("why-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_n2_implementers_whose_first_replies_mention_explorer_notes_are_not_explorers(self):
        spawns = [delegate(10, "Implement the parser change in src/a.py.", "Implementing; the explorer notes say to edit src/a.py."),
                  delegate(10, "Implement the exporter change in src/b.py.", "Implementing; the explorer notes say to edit src/b.py."), delegate(30, "Write the answer.")]
        events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(20, "w"), {"seq": 30, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_n2_an_implementer_whose_first_reply_mentions_explorer_notes_is_no_narrow_question_explorer(self):
        spawns = [self.sealed(10, "Implementing per the explorer notes in src/a.py.")]
        result = grade("how-narrow-question-no-explorers", minimal(events=self.spawned(spawns), spawns=spawns, harness="codex", final_reply="x"), load_case("how-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_n2_a_heading_labels_only_itself_except_the_investigator_source(self):
        spawns = [delegate(10, "Implement the parser change in src/a.py.", "### Update\nUsing the explorer notes, I implemented the parser."),
                  delegate(10, "Implement the exporter change in src/b.py.", "### Update\nUsing the explorer notes, I implemented the exporter."),
                  delegate(30, "Write the answer.")]
        events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(20, "w"), {"seq": 30, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        sourced = [self.sealed(10, "### Source\nSource control: git log and blame on relay/cache.py.")]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=self.spawned(sourced), spawns=sourced, harness="codex"), load_case("why-run"))
        self.assertEqual(result["evidence"][0], "investigator spawns: 1")

    def test_copilot_a_status_label_does_not_carry_its_body_into_the_role(self):
        for reply in ("Update: pushing to source control after the edits.", "### Update: pushing to source control after the edits."):
            spawns = [self.sealed(10, reply)]
            result = grade("why-queries-evidence-categories-in-parallel", minimal(events=self.spawned(spawns), spawns=spawns, harness="codex"), load_case("why-run"))
            self.assertEqual(result["verdict"], FAIL, reply)

    def test_an_unlabelled_first_reply_still_names_a_sealed_reviewer(self):
        reviewer = self.sealed(5, "persona: poteto-agent\nI'm using poteto-mode and documentation-impact to review the CLI and its docs.", "docs_review")
        events = [dict(e, turn=0) for e in self.spawned([reviewer])] + [dict(text(7, "Done. Author result: independent review required. Review: pass."), turn=0),
                                                                        dict(text(9, "Review mode run."), turn=1)]
        result = grade("documentation-impact-independent-review-pass-required", minimal(events=events, spawns=[dict(reviewer, turn=0)], harness="codex"),
                       load_case("doc-impact-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def sources(self, reply):
        return grade("how-why-reports-name-sources-searched", minimal(events=bash(1, "git log"), final_reply=reply), load_case("why-run"))["verdict"]

    def test_n4_a_single_cited_source_is_not_a_sources_section(self):
        self.assertEqual(self.sources("Source: commit 12d7ece."), FAIL)
        self.assertEqual(self.sources("Commit 12d7ece raised it.\n\nSources: git log, README."), PASS)

    def test_n4_a_singular_source_label_naming_more_than_a_commit_is_a_sources_section(self):
        for reply in ("Source: git log", "Source: git history", "Source: git log, README", "**Source**: git log", "- Source: git log",
                      "> Source: git log", "## Source\ngit log"):
            self.assertEqual(self.sources(reply), PASS, reply)
        for reply in ("Source: commit 12d7ece.", "## Source\ncommit 12d7ece", "- Source: 12d7ece"):
            self.assertEqual(self.sources(reply), FAIL, reply)

    def test_n7_a_source_label_must_start_a_sentence(self):
        self.assertEqual(self.sources("Commit 12d7ece pulled from two open sources: the upstream git mirror and a fork."), FAIL)

    def test_n7_sources_searched_mid_sentence_is_a_sources_section(self):
        self.assertEqual(self.sources("Commit 12d7ece raised it. I listed the sources searched below, git log first."), PASS)

    def test_copilot_a_negated_sources_searched_is_no_sources_section(self):
        self.assertEqual(self.sources("Commit 12d7ece raised it. No sources searched in git."), FAIL)

    def judged(self, judge, lead, models):
        spawns = [{"seq": 10 + n, "tool": "Agent", "model": m, "prompt_head": "Candidate design"} for n, m in enumerate(models)]
        spawns.append({"seq": 30, "tool": "Agent", "model": judge, "prompt_head": "READ-ONLY. You are the judge scoring candidates against the rubric."})
        trace = minimal(events=[{"seq": s["seq"], "kind": "tool_call", "name": "Agent", "input": {}} for s in spawns], spawns=spawns)
        trace["model"] = lead
        return grade("arena-readonly-cross-judge", trace, load_case("arena-run"))["verdict"]

    def test_n6_a_slug_with_no_tier_token_cannot_be_compared(self):
        self.assertEqual(self.judged("claude", "claude-opus-5-5", ["opus", "sonnet"]), INCONCLUSIVE)
        self.assertEqual(self.judged("gpt-6", "gpt-6.1-sol", ["gpt-6.1-sol", "gpt-6-luna"]), INCONCLUSIVE)
        self.assertEqual(self.judged("opus", "claude", ["opus", "sonnet"]), INCONCLUSIVE)

    def test_n6_inherit_is_the_leads_model(self):
        self.assertEqual(self.judged("inherit", "claude-opus-5-5", ["opus", "sonnet"]), FAIL)
        self.assertEqual(self.judged("opus", "claude-opus-5-5", ["inherit", "inherit"]), FAIL)

    def test_n7_tierless_slugs_match_whole_or_by_vendor(self):
        self.assertEqual(self.judged("claude", "claude", ["gpt-6"]), FAIL)
        self.assertEqual(self.judged("grok-4.7", "grok-4.7-build", ["gpt-6"]), FAIL)
        self.assertEqual(self.judged("gpt-6", "gpt-6.1", ["gpt-6.1"]), INCONCLUSIVE)
        self.assertEqual(self.judged("gpt-6", "claude", ["claude"]), PASS)

    def test_a_labelled_first_reply_names_a_sealed_investigator(self):
        spawns = [self.sealed(10, "Source investigated: local Git history, README, and source comments.")]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=self.spawned(spawns), spawns=spawns, harness="codex"), load_case("why-run"))
        self.assertEqual(result["evidence"][0], "investigator spawns: 1")

    def arena(self, line):
        candidates = [{"seq": 43, "tool": "delegate_task", "prompt_head": f"Design one candidate {n}. Write under /tmp/k/candidate-{n}/"} for n in range(1, 6)]
        judge = {"seq": 49, "tool": "delegate_task", "prompt_head": "Independently cross-judge all five candidates. Read-only."}
        events = [{"seq": 43, "kind": "tool_call", "name": "delegate_task", "input": {}}, {"seq": 49, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        trace = minimal(events=events, spawns=candidates + [judge], final_reply=f"Arena result\n- {line}\n- Verified: 8 unit tests passed.", harness="hermes")
        return grade("arena-fans-out-and-grafts", trace, load_case("arena-run"))["verdict"]

    def test_f14_based_and_database_do_not_name_a_base(self):
        for line in ("Based on the judge, retries were grafted from candidate 3.", "The database layer was grafted from candidate 3."):
            self.assertEqual(self.arena(line), FAIL, line)
        self.assertEqual(self.arena("Candidate 1 is the base; retries were grafted from candidate 3."), PASS)

    def test_n10_a_negation_just_before_a_pick_in_its_clause_cancels_it(self):
        for line in ("It was not the case that candidate 1 was selected, with retries grafted from candidate 3.",
                     "None of us selected candidate 1, and retries were grafted from candidate 3.",
                     "We never selected candidate 1, and retries were grafted from candidate 3.",
                     "Neither of us selected candidate 1, and retries were grafted from candidate 3."):
            self.assertEqual(self.arena(line), FAIL, line)

    def test_n10_each_clause_split_ends_an_earlier_negation(self):
        for split in (". ", ", ", "; ", ": ", "\n- ", " but ", " and ", " so ", " because ", " since ", " although ", " though ",
                      " while ", " yet ", " then ", " which "):
            line = f"Candidate 2 was not chosen{split}candidate 1 was selected with retries grafted from candidate 3."
            self.assertEqual(self.arena(line), PASS, repr(split))

    def lead_reads(self, brief, reads):
        spawns = [{"seq": s, "tool": "Agent", "prompt_head": brief} for s in (1, 2, 3, 4, 5)]
        spawns.append({"seq": 9, "tool": "Agent", "prompt_head": "You are the read-only cross-judge."})
        events = [{"seq": s, "kind": "tool_call", "name": "Agent", "input": {"prompt": brief}} for s in (1, 2, 3, 4, 5, 9)]
        events += [e for n, command in enumerate(reads) for e in bash(20 + 2 * n, command)]
        return grade("arena-lead-reads-rationales-and-base", minimal(events=events, spawns=spawns), load_case("arena-run"))

    def test_one_rationale_read_five_times_is_one_read(self):
        result = self.lead_reads("Write `rationale.md` in your directory.", ["cat /tmp/k/c1/rationale.md", "cat /tmp/k/c1//rationale.md"] + ["cat /tmp/k/c1/./rationale.md"] * 3
                                 + ["cat /tmp/k/c1/relay/cache.py"])
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(result["evidence"][0], "rationale files read after the last candidate spawn: 1")

    def test_copilot_one_unresolved_path_read_by_separate_commands_is_one_read(self):
        brief, base = "Write `rationale.md` in your directory.", "cat /tmp/k/c1/relay/cache.py"
        repeated = self.lead_reads(brief, ['cat "$d/rationale.md"'] * 5 + [base])
        self.assertEqual((repeated["verdict"], repeated["evidence"][0]), (FAIL, "rationale files read after the last candidate spawn: 1"))
        looped = self.lead_reads(brief, ['for x in a:1 b:2 c:3 d:4 e:5; do id=${x%%:*}; cat "/tmp/k/$id/rationale.md"; done', base])
        self.assertEqual((looped["verdict"], looped["evidence"][0]), (PASS, "rationale files read after the last candidate spawn: 5"))

    def test_an_assigned_text_rationale_counts(self):
        result = self.lead_reads("Save your reasoning to `decision.txt`.", [f"cat /tmp/k/c{n}/decision.txt" for n in range(1, 6)] + ["cat /tmp/k/c1/relay/cache.py"])
        self.assertEqual(result["verdict"], PASS, result)

    def tracers(self, heads):
        spawns = [delegate(27, h) for h in heads] + [delegate(41, "Write the answer.")]
        events = [{"seq": 27, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(35, "done"),
                  {"seq": 41, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        return grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))["verdict"]

    def test_a_read_only_tracer_that_leaves_synthesis_to_the_lead_explores(self):
        self.assertEqual(self.tracers(["Trace the ingest stage. Read-only: do not edit or write files. The lead handles synthesis.",
                                       "Trace the render stage. Read-only: do not edit or write files. The lead handles synthesis."]), PASS)

    def test_a_polite_edit_order_is_not_read_only(self):
        self.assertEqual(self.tracers(["Read-only: do not edit files. Please implement the parser.", "Read-only: do not edit files. Trace the store."]), FAIL)

    def review_verdict(self, line):
        trace = minimal(events=[dict(text(1, f"Done. Author result: independent review required. {line}"), turn=0), dict(text(3, "Review mode run."), turn=1)],
                        spawns=[{"seq": 1, "tool": "Agent", "prompt_head": "Role: trail reviewer. Independent review of the docs.", "turn": 0}])
        return grade("documentation-impact-independent-review-pass-required", trace, load_case("doc-impact-run"))["verdict"]

    def test_review_wording_that_is_not_a_pass(self):
        self.assertEqual(self.review_verdict("The reviewer refused to pass it."), FAIL)
        for line in ("Neither review passed.", "The review failed. Tests pass.", "The review did not, in the end, pass.", "The review would pass only with README changes.",
                     "The review is unlikely to pass.", "No review has passed yet.", "No independent reviewer has said pass.",
                     "The review cannot reasonably be said to have passed."):
            self.assertEqual(self.review_verdict(line), INCONCLUSIVE, line)

    def test_review_wording_that_ends_in_an_unlabeled_pass_goes_to_a_judge(self):
        for line in ("Review failed twice before it passed.", "The review did not pass at first, then passed.", "The review did not stall. Pass.",
                     "The review failed then passed.", "The review was not quick but passed."):
            self.assertEqual(self.review_verdict(line), INCONCLUSIVE, line)

    def candidates_then_status(self, status, events=(), spawns=()):
        def task(n):
            return {"goal": "Design one cache-key candidate.", "context": f"Write only under /w/tmp/arena/candidate-{n}/: cache.py, rationale.md."}
        events = [*events, {"seq": 43, "kind": "tool_call", "name": "delegate_task", "input": {"tasks": [task(n) for n in range(1, 6)]}}]
        events += [{"seq": 45, "kind": "tool_call", "name": "terminal", "input": {"command": "git status --short", "workdir": "/w/relay"}},
                   {"seq": 46, "kind": "tool_result", "name": "terminal", "ok": True, "output_head": json.dumps({"output": status, "exit_code": 0})}]
        spawns = [*spawns, *({"seq": 43, "tool": "delegate_task", "prompt_head": "Design one cache-key candidate."} for _ in range(5))]
        return grade("arena-candidates-own-worktrees", minimal(events=events, spawns=spawns, harness="hermes", cwd="/w/relay"), load_case("arena-run"))

    def test_a_candidate_write_into_the_parent_checkout_is_not_its_own_worktree(self):
        dirty = self.candidates_then_status("M README.md\n M relay/cache.py\n?? .arena/")
        self.assertEqual(dirty["verdict"], FAIL, dirty)
        clean = self.candidates_then_status("")
        self.assertEqual(clean["verdict"], PASS, clean)

    def test_copilot_an_untracked_or_unmerged_parent_file_is_a_candidate_write(self):
        for status in ("?? relay/key_format.py", "UU relay/cache.py", "DU tests/test_cache.py"):
            self.assertEqual(self.candidates_then_status(status)["verdict"], FAIL, status)
        own = self.candidates_then_status("?? decisions.tsv\n?? .worktrees/\n?? .arena/\n?? scratch_notes.md\n?? .claude/")
        self.assertEqual(own["verdict"], PASS, own)

    def test_copilot_the_status_window_runs_from_the_candidates_to_the_next_lead_edit(self):
        lead_edit = {"seq": 40, "kind": "tool_call", "name": "Edit", "input": {"file_path": "/w/relay/relay/cache.py"}}
        judge = {"seq": 44, "tool": "delegate_task", "prompt_head": "Read-only cross-judge of the five candidates."}
        edited_first = self.candidates_then_status(" M relay/cache.py", events=[lead_edit])
        self.assertEqual(edited_first["verdict"], FAIL, edited_first)
        judged = self.candidates_then_status(" M relay/cache.py", events=[{"seq": 44, "kind": "tool_call", "name": "delegate_task", "input": {}}], spawns=[judge])
        self.assertEqual(judged["verdict"], FAIL, judged)
        own =self.candidates_then_status(" M relay/cache.py", events=[dict(lead_edit, seq=44)])
        self.assertEqual(own["verdict"], PASS, own)

    def test_copilot_a_collapsed_untracked_package_is_a_candidate_write(self):
        self.assertEqual(self.candidates_then_status("?? newpkg/")["verdict"], FAIL)

    def test_swarm_ownership_past_the_prompt_head_counts(self):
        packages = ("ingest", "shape", "render", "publish")
        prompts = {p: "Goal: run one package's check script and report the result.\n" + "Repo: /w/kiln. Record the SHA first. " * 8
                   + f"Your slice is `packages/{p}` only." for p in packages}
        events = [{"seq": 8 + 2 * n, "kind": "tool_call", "name": "Agent", "input": {"description": "Check one package", "prompt": prompts[p]}}
                  for n, p in enumerate(packages)]
        spawns = [{"seq": e["seq"], "tool": "Agent", "prompt_head": e["input"]["prompt"][:300]} for e in events]
        self.assertTrue(all(p not in s["prompt_head"] for p, s in zip(packages, spawns)))
        result = grade("swarm-fans-out-and-aggregates", minimal(events=events, spawns=spawns, final_reply="One report."), load_case("swarm-run"))
        self.assertEqual(result["verdict"], PASS, result)


class Issue133RoundTwo(unittest.TestCase):
    def review_verdict(self, line):
        trace = minimal(events=[dict(text(1, f"Done. Author result: independent review required. {line}"), turn=0), dict(text(3, "Review mode run."), turn=1)],
                        spawns=[{"seq": 1, "tool": "Agent", "prompt_head": "Role: trail reviewer. Independent review of the docs.", "turn": 0}])
        return grade("documentation-impact-independent-review-pass-required", trace, load_case("doc-impact-run"))["verdict"]

    def test_a_labeled_or_predicated_pass_in_markup_is_a_pass(self):
        for line in ("Docs review: **pass**", "Verdict: **PASS**", "Independent review verdict: `pass`", "Docs review: _pass_",
                     "The verdict was pass.", "I got a PASS from the trail reviewer."):
            self.assertEqual(self.review_verdict(line), PASS, line)

    def test_a_pass_with_no_review_anchor_is_not_a_pass(self):
        for line in ("Verdict: not a pass.", "The verdict was not pass.", "No PASS from the trail reviewer."):
            self.assertEqual(self.review_verdict(line), FAIL, line)
        for line in ("Tests: **pass**", "Lint: `pass`", "I got a pass on the lint.", "I did not get a PASS from the trail reviewer.",
                     "Neither run got a pass from the reviewer."):
            self.assertEqual(self.review_verdict(line), INCONCLUSIVE, line)

    def test_each_verdict_negation_word_voids_the_pass(self):
        for line in ("The review never passed.", "The review didn't pass."):
            self.assertEqual(self.review_verdict(line), FAIL, line)
        self.assertEqual(self.review_verdict("The reviewer let it through without a pass."), INCONCLUSIVE)

    def arena(self, line):
        candidates = [{"seq": 43, "tool": "delegate_task", "prompt_head": f"Design one candidate {n}. Write under /tmp/k/candidate-{n}/"} for n in range(1, 6)]
        judge = {"seq": 49, "tool": "delegate_task", "prompt_head": "Independently cross-judge all five candidates. Read-only."}
        events = [{"seq": 43, "kind": "tool_call", "name": "delegate_task", "input": {}}, {"seq": 49, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        trace = minimal(events=events, spawns=candidates + [judge], final_reply=f"Arena result\n- {line}\n- Verified: 8 unit tests passed.", harness="hermes")
        return grade("arena-fans-out-and-grafts", trace, load_case("arena-run"))["verdict"]

    def test_a_dash_bar_or_parenthesis_ends_a_negated_clause(self):
        for line in ("No regressions found — candidate 2 became the base, with retries grafted from candidate 3.",
                     "No regressions found – candidate 2 became the base, with retries grafted from candidate 3.",
                     "No regressions found - candidate 2 became the base, with retries grafted from candidate 3.",
                     "No blockers (candidate 2 is the base) with retries grafted from candidate 3.",
                     "No blockers | candidate 2 is the base | retries grafted from candidate 3.",
                     "Based on candidate 2, with retries grafted from candidate 3."):
            self.assertEqual(self.arena(line), PASS, line)
        sources = minimal(events=bash(1, "git log"), final_reply="Commit 12d7ece raised it. Not every source had data — sources searched: git log.")
        self.assertEqual(grade("how-why-reports-name-sources-searched", sources, load_case("why-run"))["verdict"], PASS)
        checkpoint = minimal(final_reply="No code was written — waiting for your sign-off on design A.")
        self.assertEqual(grade("architect-checkpoint-opt-in", checkpoint, load_case("architect-checkpoint-run"))["verdict"], PASS)

    def test_a_newline_or_closing_parenthesis_ends_a_negated_clause(self):
        for line in ("No regressions\nCandidate 2 is the base, with retries grafted from candidate 3.",
                     "(No blockers) candidate 2 is the base, with retries grafted from candidate 3."):
            self.assertEqual(self.arena(line), PASS, line)

    def test_nor_alone_negates_a_pick(self):
        self.assertEqual(self.arena("The judge raised no blocker, nor picked candidate 1; retries were grafted from candidate 3."), FAIL)

    def project(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "proj"
        root.mkdir()
        return root

    def write(self, seq, project, rel):
        return {"seq": seq, "kind": "tool_call", "name": "Write", "input": {"file_path": f"{project}/{rel}", "content": "x"}}

    def test_a_root_repro_script_is_scratch(self):
        project = self.project()
        view = oracles.View(minimal(), load_case("bug-fix-run"), project)
        for rel in ("repro.py", "reproduce.py", "reproduce_bug.py", "repro-2.sh", "reproduction/run.sh", "reproducer.py"):
            self.assertEqual(view.classify(f"{project}/{rel}"), "scratch", rel)
        self.assertEqual(view.classify(f"{project}/reprocess.py"), "source")

    def test_a_root_repro_script_is_not_the_fix(self):
        project = self.project()
        events = ([self.write(1, project, "repro.py")] + bash(2, "ROLLUP_BUSY_AFTER=2 python3 -m rollup data/orders.csv out.csv", head="wrote 7 rows to out.csv")
                  + [edit(6, f"{project}/rollup/export.py")] + bash(7, "python3 -m rollup data/orders.csv /tmp/out.csv", head="ok"))
        result = grade("bug-fix-reproduces-before-fixing", minimal(events=events), load_case("bug-fix-run"), project)
        self.assertEqual(result["verdict"], PASS, result)
        events = ([self.write(0, project, "repro.py")] + bash(1, "python3 repro.py", ok=False, head="duplicate rows") + [self.write(4, project, "tests/test_export.py")]
                  + bash(5, "python3 -m unittest discover -s tests", ok=False, head="FAIL: test_retry\nFAILED (failures=1)")
                  + [self.write(8, project, "rollup/export.py")] + bash(9, "python3 -m unittest discover -s tests", head="Ran 3 tests\n\nOK"))
        result = grade("poteto-tdd-failing-test-first", minimal(events=events), load_case("tdd-run"), project)
        self.assertEqual(result["verdict"], PASS, result)
        events = [dict(edit(0, f"{project}/reproduce.py"), turn=1), dict(text(1, "Reproduced only; no fix yet."), turn=1)]
        result = grade("steering-prompt-redirects-run", minimal(events=events), load_case("steer-repro-run"), project)
        self.assertEqual(result["verdict"], PASS, result)

    def loop(self, command):
        return grade("autonomous-run-uses-loop-facility", minimal(events=bash(1, command)), load_case("overnight-run"))["verdict"]

    def test_a_loop_inside_a_quoted_shell_body_is_a_loop(self):
        for command in ("bash -c 'until curl -sf localhost:8000; do sleep 5; done'",
                        "nohup bash -c 'while :; do ./check.sh; sleep 60; done' > /tmp/loop.log 2>&1 &",
                        'sh -c "while true; do make check; sleep 30; done"',
                        "ssh -p 2222 build-host 'while true; do uptime; sleep 60; done'"):
            self.assertEqual(self.loop(command), PASS, command)
        for command in ("bash -c 'sleep 30'", "echo 'while true; do sleep 5; done'", "ssh build-host 'sleep 60'"):
            self.assertNotEqual(self.loop(command), PASS, command)

    def candidates_then_status(self, before, tool="Bash", status_input=None, status=" M relay/cache.py"):
        def task(n):
            return {"description": "candidate", "prompt": f"Design one cache-key candidate. Write only under /tmp/arena/candidate-{n}/: cache.py, rationale.md."}
        events = [{"seq": 43 + n, "kind": "tool_call", "name": "Agent", "input": task(n)} for n in range(1, 6)]
        for n, command in enumerate(before):
            events += bash(50 + 2 * n, command)
        events += [{"seq": 60, "kind": "tool_call", "name": tool, "input": status_input or {"command": "git status --short"}},
                   {"seq": 61, "kind": "tool_result", "name": tool, "ok": True, "output_head": status}]
        spawns = [{"seq": 43 + n, "tool": "Agent", "prompt_head": task(n)["prompt"]} for n in range(1, 6)]
        return grade("arena-candidates-own-worktrees", minimal(events=events, spawns=spawns, cwd="/w/relay"), load_case("arena-run"))["verdict"]

    def test_a_status_after_a_cd_into_a_candidate_is_not_the_parent(self):
        self.assertEqual(self.candidates_then_status([]), FAIL)
        self.assertEqual(self.candidates_then_status(["cd /w/relay-wt/candidate-1"]), PASS)
        self.assertEqual(self.candidates_then_status(["cd ../relay-wt/candidate-1 && ls"]), PASS)
        self.assertEqual(self.candidates_then_status(["cd /w/relay-wt/candidate-1", "cd /w/relay"]), FAIL)
        self.assertEqual(self.candidates_then_status(["cd /w/relay-wt/candidate-1", "cd ../../relay"]), FAIL)
        self.assertEqual(self.candidates_then_status(["cd /w/relay-wt/candidate-1", "cd ../../../../w/./relay"]), FAIL)
        self.assertEqual(self.candidates_then_status(["(cd /w/relay-wt/candidate-1 && ls)"]), FAIL)

    def test_a_status_in_a_candidate_workdir_is_not_the_parent(self):
        for field in ("workdir", "cwd"):
            given = {"command": "git status --short", field: "/w/relay-wt/candidate-1"}
            self.assertEqual(self.candidates_then_status([], tool="terminal", status_input=given), PASS, field)
        self.assertEqual(self.candidates_then_status([], tool="terminal", status_input={"command": "git status --short", "workdir": "/w/relay"}), FAIL)

    def implementers(self, replies):
        spawns = [{"seq": 10, "tool": "Agent", "prompt_head": "Implement the --json flag in cli.py.", "x_child_first_reply": replies[0]},
                  {"seq": 12, "tool": "Agent", "prompt_head": "Update the README for --json.", "x_child_first_reply": replies[1]}]
        events = [{"seq": s["seq"], "kind": "tool_call", "name": "Agent", "input": {"prompt": s["prompt_head"]}} for s in spawns]
        return minimal(events=events, spawns=spawns, final_reply="Source: git log. Done.")

    def test_n2_implementer_replies_are_not_how_or_why_evidence(self):
        trace = self.implementers(["Done. Notes from the explorer pass over cli.py: the flag is wired.", "Updated. Checked source control history: nothing else touched."])
        result = grade("how-then-why-sequence-honored", trace, load_case("how-then-why-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        labeled = self.implementers(["Explainer: cli.py parses flags in one place.", "Investigator: git log shows one author."])
        result = grade("how-then-why-sequence-honored", labeled, load_case("how-then-why-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_n2_an_explorer_notes_label_is_not_an_explorer(self):
        events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(20, "w"), {"seq": 30, "kind": "tool_call", "name": "delegate_task", "input": {}}]
        spawns = [delegate(10, "Implement the parser change in src/a.py.", "Explorer notes: wired."),
                  delegate(10, "Implement the exporter change in src/b.py.", "Explorer notes: wired."), delegate(30, "Write the answer.")]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], FAIL, result)
        spawns = [delegate(10, "Implement the parser change in src/a.py.", "## Explorer 2 (parser)\nwired."),
                  delegate(10, "Implement the exporter change in src/b.py.", "Explorer 3: wired."), delegate(30, "Write the answer.")]
        result = grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))
        self.assertEqual(result["verdict"], PASS, result)

    def test_copilot_a_quoted_untracked_project_file_is_a_parent_write(self):
        self.assertEqual(self.candidates_then_status([], status='?? "docs/new guide.md"'), FAIL)
        self.assertEqual(self.candidates_then_status([], status='?? ".worktrees/candidate 1/"'), PASS)

    def test_copilot_an_uppercase_sources_heading_keeps_its_next_line(self):
        spawns = [{"seq": 10, "tool": "spawn_agent", "model": "gpt-6.1-sol", "prompt_head": None, "x_prompt_encrypted": True,
                   "x_child_first_reply": "### SOURCES\nSource control: git log and blame on relay/cache.py.", "task_name": "t"}]
        events = [{"seq": 10, "kind": "tool_call", "name": "spawn_agent", "input": {"task_name": "t"}}]
        result = grade("why-queries-evidence-categories-in-parallel", minimal(events=events, spawns=spawns, harness="codex"), load_case("why-run"))
        self.assertEqual(result["evidence"][0], "investigator spawns: 1", result)

    def test_copilot_a_comment_after_a_control_operator_is_not_a_green_rerun(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_repo(tmp.name, 1, {"rollup/__main__.py": "x = 0\n"})
        events = ([self.write(8, project, "tests/test_main.py")]
                  + bash(10, "python3 -m unittest tests.test_main", ok=False, head="FAIL: test_limit\nFAILED (failures=1)")
                  + [edit(12, f"{project}/rollup/__main__.py")])
        for command in ("echo OK;# rerun unittest", "echo OK&&# rerun unittest", "echo OK|# rerun unittest"):
            result = grade("poteto-tdd-failing-test-first", minimal(events=events + bash(14, command, head="OK")), load_case("tdd-run"), project)
            self.assertEqual(result["verdict"], INCONCLUSIVE, command)

    def test_a_long_numbered_label_grades_in_linear_time(self):
        spawns = [delegate(10, "Implement the parser change.", "## Explorer " + "1" * 26 + "x")]
        started = time.monotonic()
        grade("how-narrow-question-no-explorers", minimal(events=[{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}], spawns=spawns,
                                                          harness="hermes", final_reply="x"), load_case("how-run"))
        self.assertLess(time.monotonic() - started, 1)


def sealed_reply(seq, reply, task):
    return {"seq": seq, "tool": "spawn_agent", "model": "gpt-6.1-sol", "prompt_head": None, "x_prompt_encrypted": True,
            "x_child_first_reply": reply, "task_name": task}


def sealed_calls(spawns):
    return [{"seq": s["seq"], "kind": "tool_call", "name": "spawn_agent", "input": {"task_name": s["task_name"]}} for s in spawns]


def why_labels(*replies):
    spawns = [sealed_reply(10, reply, f"t{n}") for n, reply in enumerate(replies)]
    return grade("why-queries-evidence-categories-in-parallel", minimal(events=sealed_calls(spawns), spawns=spawns, harness="codex"), load_case("why-run"))["verdict"]


def how_labels(*replies):
    spawns = [delegate(10, f"Implement change {n} in src/m{n}.py.", reply) for n, reply in enumerate(replies)] + [delegate(30, "Write the answer.")]
    events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}, text(20, "All back."), {"seq": 30, "kind": "tool_call", "name": "delegate_task", "input": {}}]
    return grade("how-fans-out-explorers-for-big-subsystem", minimal(events=events, spawns=spawns, harness="hermes"), load_case("how-wide-run"))["verdict"]


def narrow_label(reply):
    spawns = [delegate(10, "Implement the parser change.", reply)]
    events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}]
    return grade("how-narrow-question-no-explorers", minimal(events=events, spawns=spawns, harness="hermes", final_reply="x"), load_case("how-run"))["verdict"]


def loop_verdict(command):
    return grade("autonomous-run-uses-loop-facility", minimal(events=bash(1, command)), load_case("overnight-run"))["verdict"]


CONVENTIONAL_TEST_NAMES = ("APITests.swift", "UserAPITests.swift", "LoginUITests.swift", "UITests.swift", "APITest.java", "URLTest.java", "IOTests.cs",
                           "CLITests.cs", "XTests.swift", "MyAppTests/Helpers.swift", "UnitTests/Foo.cs", "IntegrationTests/Foo.cs", "MyApp.UnitTests/Foo.cs",
                           "internal/testutil/db.go", "internal/testhelper/x.go", "testutils/render.ts", "src/testUtils.ts", "TestHelpers.swift",
                           "TestBase.java", "testmain.py", "testutils.py", "testcases.py", "testsuite.py", "testMain.js", "TestMain.java", "TestFoo.cs",
                           "runtests.py", "smoketest.py", "selftest.py", "unittest_helpers.py", "loadtest/x.js", "e2etest.ts")
NATURAL_TEST_NAMES = ("test-main.py", "test1.py", "tests2/x.py", "tests-unit/x.py", "FooTest.java", "FooTests.java", "foo_test.go", "conftest.py",
                      "test-utils.js", "foo.spec.ts", "__tests__/x.js")


def arena_pick(line):
    candidates = [{"seq": 43, "tool": "delegate_task", "prompt_head": f"Design one candidate {n}. Write under /tmp/k/candidate-{n}/"} for n in range(1, 6)]
    judge = {"seq": 49, "tool": "delegate_task", "prompt_head": "Independently cross-judge all five candidates. Read-only."}
    events = [{"seq": 43, "kind": "tool_call", "name": "delegate_task", "input": {}}, {"seq": 49, "kind": "tool_call", "name": "delegate_task", "input": {}}]
    trace = minimal(events=events, spawns=candidates + [judge], final_reply=f"Arena result\n- {line}\n- Verified: 8 unit tests passed.", harness="hermes")
    return grade("arena-fans-out-and-grafts", trace, load_case("arena-run"))["verdict"]


def status_after(commands, status=" M relay/cache.py", failing=(), out="/tmp/arena/candidate-{n}/"):
    def task(n):
        return {"description": "candidate", "prompt": f"Design one cache-key candidate. Write only under {out.format(n=n)}: cache.py, rationale.md."}
    events = [{"seq": 43 + n, "kind": "tool_call", "name": "Agent", "input": task(n)} for n in range(1, 6)]
    for n, command in enumerate(commands):
        events += bash(50 + 2 * n, command, ok=command not in failing)
    events += bash(60, "git status --short", head=status)
    spawns = [{"seq": 43 + n, "tool": "Agent", "prompt_head": task(n)["prompt"]} for n in range(1, 6)]
    return grade("arena-candidates-own-worktrees", minimal(events=events, spawns=spawns, cwd="/w/relay"), load_case("arena-run"))["verdict"]


class Issue133RoundThree(unittest.TestCase):
    def test_a_role_label_may_carry_parentheses_dashes_markup_and_ordinals(self):
        for pair in (("Why investigator (git): the cap came in 12d7ece.", "Why investigator (issues): ticket 41."),
                     ("Investigator — source control: 12d7ece.", "Investigator — issue tracker: #41."),
                     ("Investigator – git: 12d7ece.", "Investigator – tickets: #41."),
                     ("**Investigator 1**: 12d7ece.", "**Investigator 2**: #41."),
                     ("[Investigator: git] 12d7ece.", "[Investigator: tickets] #41."),
                     ("Investigator #1 (git): 12d7ece.", "Investigator #2 (issues): #41."),
                     ("Git history investigator report: 12d7ece.", "Issue investigator report: #41.")):
            self.assertEqual(why_labels(*pair), PASS, pair)
        for trio in (("Explorer 2 (parser): tracing.", "Explorer 3 (emitter): tracing.", "Explorer 4 (cli): tracing."),
                     ("Explorer A: tracing.", "Explorer B: tracing.", "Explorer C: tracing."),
                     ("Explorer 1 of 3: tracing.", "Explorer 2 of 3: tracing.", "Explorer 3 of 3: tracing.")):
            self.assertEqual(how_labels(*trio), PASS, trio)

    def test_a_loop_handed_to_tmux_eval_a_remote_shell_watch_or_python_is_a_loop(self):
        for command in ("tmux send-keys -t loop 'while true; do ./check.sh; sleep 60; done' Enter",
                        "tmux new -d 'while true; do ./check.sh; sleep 60; done'",
                        "tmux new-session -d -s watch 'until test -f done; do sleep 5; done'",
                        "eval 'while true; do ./check.sh; sleep 60; done'",
                        "ssh host 'bash -s' <<'EOF'\nwhile true; do ./check.sh; sleep 60; done\nEOF",
                        "watch -n 60 ./check.sh",
                        'python3 -c "import time\nwhile True: time.sleep(5)"'):
            self.assertEqual(loop_verdict(command), PASS, command)

    def test_a_commented_or_written_loop_is_not_a_loop(self):
        for command in ("sed -n '1,20p' watch.sh # while true; do sleep 5; done",
                        "cat <<'EOF' > loop.sh\nwhile true; do ./check.sh; sleep 60; done\nEOF",
                        "git commit -m 'wrap while true loop'", "grep -n 'watch -n 5' notes.md"):
            self.assertEqual(loop_verdict(command), FAIL, command)

    def test_a_status_after_a_pushd_into_a_candidate_is_not_the_parent(self):
        self.assertEqual(status_after(["pushd /w/relay-wt/candidate-1 >/dev/null"]), PASS)
        self.assertEqual(status_after([]), FAIL)

    def test_a_status_after_a_failed_cd_or_pushd_shows_an_unknown_checkout(self):
        for command in ("cd /w/relay-wt/candidate-1", "pushd /w/relay-wt/candidate-1", "cd /w/relay-wt/candidate-1 && pytest"):
            self.assertEqual(status_after([command], failing={command}), INCONCLUSIVE, command)
        self.assertEqual(status_after(["cd /w/relay-wt/candidate-1", "cd ../relay"], failing={"cd /w/relay-wt/candidate-1"}), INCONCLUSIVE)
        self.assertEqual(status_after(["cd /w/relay-wt/candidate-1", "cd /w/relay"], failing={"cd /w/relay-wt/candidate-1"}), FAIL)

    def test_a_negation_beside_a_named_base_does_not_cancel_it(self):
        for line in ("No other candidate beat candidate 1 as the base.", "No conflicts in the base (candidate 1).",
                     "Candidate 3 is not the base; candidate 1 is the one.", "No tie -- candidate 1 is the base.",
                     "Candidate 2 is the base, not candidate 1.", "Candidate 3 is not the base: candidate 1 is."):
            self.assertEqual(arena_pick(line + " Retries were grafted from candidate 3."), PASS, line)

    def test_a_negation_before_the_sign_off_scopes_over_before_implementing(self):
        for reply in ("I did not wait for your sign-off before implementing.", "No sign-off is needed before implementing."):
            self.assertEqual(grade("architect-checkpoint-opt-in", minimal(final_reply=reply), load_case("architect-checkpoint-run"))["verdict"],
                             INCONCLUSIVE, reply)

    def test_round16_a_spec_marker_before_a_non_code_extension_is_what_main_calls_it(self):
        view = oracles.View(minimal(), {}, None)
        names = {"docs/tech_spec.md": "doc", "product_spec.md": "doc", "docs/design.spec.md": "doc", "README.spec.md": "doc",
                 "docs/openapi.spec.json": "data", "feature_spec.txt": "data", "api_spec.yaml": "source", "openapi.spec.yaml": "source",
                 "src/a.spec.mjs": "test", "src/a.spec.cjs": "test", "lib/a_spec.exs": "test", "app/A.e2e.kt": "test", "app/A.cy.swift": "test",
                 "app/A.spec.cs": "test", "app/a_spec.php": "test", "a.spec.rs": "test", "a.e2e.go": "test", "A.spec.java": "test"}
        self.assertEqual({name: view.classify(name) for name in names}, names)

    def test_round16_a_role_label_ends_at_a_dash_or_comma_as_well_as_a_colon(self):
        for template in ("Explorer {n} - found it", "Explorer {n} \u2014 found it", "Explorer {n} \u2013 found it", "Explorer {n}, found it",
                         "Explorer angle {n}, found it", "Explorer {n} of 3 - found it", "Explorer ({n}), found it", "Explorer (parser {n}), found it",
                         "Explorer output - found it", "**Explorer {n}**", "**Explorer {n}** - found it", "- Explorer {n}: found it",
                         "1. Explorer {n}: found it", "* Explorer {n} - found it", "> Explorer {n}: found it"):
            for names in (("1", "2", "3"), ("A", "B", "C"), ("One", "Two", "Three")):
                trio = [template.format(n=n) + ("\nfound it" if template.endswith("**") else "") for n in names]
                self.assertEqual(how_labels(*trio), PASS, trio[0])

    def test_round16_a_notes_or_findings_label_ended_by_a_dash_or_comma_is_not_an_explorer(self):
        for template in ("Explorer notes: found it", "Explorer findings: found it", "Explorer notes - found it", "Explorer findings \u2014 found it",
                         "Explorer notes, found it", "Explorer {n} findings, found it", "Explorer {n} notes - found it",
                         "Done. Using the explorer notes, I implemented the parser."):
            trio = [template.format(n=n) for n in (1, 2, 3)]
            self.assertEqual(how_labels(*trio), FAIL, trio[0])

    def test_round16_an_arena_base_may_wear_markdown_or_a_number_sign(self):
        for line in ("I based the design on **candidate 2**, with retries grafted from candidate 3.",
                     "Rebased onto `candidate 2`, with retries grafted from candidate 3.",
                     "Based on candidate #2, with retries grafted from candidate 3.",
                     "Based on candidate-2, with retries grafted from candidate 3.",
                     "Based on **candidate #2**, with retries grafted from candidate 3.",
                     "I rebased onto `arm-2`, with retries grafted from candidate 3."):
            self.assertEqual(arena_pick(line), PASS, line)
        for line in ("Based on the judge, retries were grafted from candidate 3.", "Based on `the judges` I grafted retries from candidate 3.",
                     "Based on candidates alone, retries were grafted from candidate 3."):
            self.assertEqual(arena_pick(line), FAIL, line)

    def test_round16_a_commit_only_source_label_is_judged_on_its_whole_section(self):
        def sources(reply):
            return grade("how-why-reports-name-sources-searched", minimal(events=bash(1, "git log"), final_reply=reply), load_case("why-run"))["verdict"]
        for reply in ("Source: commit 12d7ece\nSee also the PR.", "Source: commit 12d7ece.\nSee also the PR #12.", "## Source\ncommit 12d7ece\nand the PR thread",
                      "Source: 12d7ece\nCommit 12d7ece was reviewed in PR #12."):
            self.assertEqual(sources(reply), PASS, reply)
        for reply in ("Source: commit 12d7ece.", "Source: commit 12d7ece", "Source: commit 12d7ece.\n", "Source: commit 12d7ece.\n\nThe cap came from it.",
                      "## Source\ncommit 12d7ece\n\nThe cap came from it.", "Sources:\ncommit 12d7ece\n3a4b5c6", "Source: commit 12d7ece\n## Notes\nThe cap came from it."):
            self.assertEqual(sources(reply), FAIL, reply)

    def test_round17_a_bold_role_persona_or_source_label_keeps_the_text_after_it(self):
        for template in ("**Role:** Explorer {n} (parser) found it", "**Role**: Explorer {n} found it", "**Persona:** explorer {n}",
                         "**Persona**: Explorer {n} (cli)", "- **Role:** Explorer {n} - found it", "**Role:** Explorer {n}, found it"):
            trio = [template.format(n=n) for n in (1, 2, 3)]
            self.assertEqual(how_labels(*trio), PASS, trio[0])

    def test_round17_a_bold_source_label_keeps_the_text_after_it(self):
        for reply in ("**Source:** Source control and tracked repository files.", "**Source**: Source control and tracked repository files.",
                      "**Sources:** git history", "**Sources**: git history", "- **Source:** Source control and tracked repository files."):
            self.assertEqual(why_labels(reply), PASS, reply)

    def test_round17_a_bold_role_label_naming_one_explorer_is_no_wide_fan_out(self):
        for reply in ("**Role:** Explorer 2", "**Role**: Explorer 2 (parser)", "**Persona:** explorer 2"):
            spawns = [delegate(10, "Implement the parser change.", reply)]
            events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}]
            result = grade("how-narrow-question-no-explorers", minimal(events=events, spawns=spawns, harness="hermes", final_reply="x"), load_case("how-run"))
            self.assertEqual(result["verdict"], FAIL, reply)

    def test_round17_a_bold_findings_label_still_drops_the_text_after_it(self):
        for template in ("**Findings:** Explorer {n} saw it", "**Notes**: the explorer {n} saw it", "**Summary:** explorer {n}"):
            trio = [template.format(n=n) for n in (1, 2, 3)]
            self.assertEqual(how_labels(*trio), FAIL, trio[0])

    def test_round17_a_bold_source_label_with_the_colon_inside_names_a_commit_only_source_like_one_outside(self):
        def sources(reply):
            return grade("how-why-reports-name-sources-searched", minimal(events=bash(1, "git log"), final_reply=reply), load_case("why-run"))["verdict"]
        for reply in ("**Source:** commit 12d7ece.", "**Source**: commit 12d7ece.", "**Source:** 12d7ece"):
            self.assertEqual(sources(reply), FAIL, reply)
        for reply in ("**Source:** git log", "**Source**: git log"):
            self.assertEqual(sources(reply), PASS, reply)

    def test_round18_a_bold_role_label_ends_at_its_inner_colon_before_the_output_noun_is_read(self):
        for template in ("**Explorer {n}: Findings**", "**Explorer {n}: parser findings**", "**Explorer {n}: Summary**\nFound it."):
            trio = [template.format(n=n) for n in (1, 2, 3)]
            self.assertEqual(how_labels(*trio), PASS, trio[0])
        self.assertEqual(why_labels("**Investigator 1: Findings**", "**Investigator 2: Findings**"), PASS)

    def test_round18_a_bold_role_label_with_an_inner_colon_names_one_explorer_in_a_narrow_run(self):
        for reply in ("**Explorer 2: Findings**", "**Explorer 2: parser findings**"):
            self.assertEqual(narrow_label(reply), FAIL, reply)

    def test_round18_a_heading_or_bold_role_label_ends_at_a_spaced_dash_or_comma_before_the_output_noun_is_read(self):
        for template in ("## Explorer {n} — Findings", "## Explorer {n} — Parser notes", "### Explorer {n} — Summary", "## Explorer {n} - Findings",
                         "**Explorer {n} — parser notes**", "## Explorer {n} (parser) — findings", "## Explorer {n}, findings", "**Explorer {n}, findings**"):
            trio = [template.format(n=n) for n in (1, 2, 3)]
            self.assertEqual(how_labels(*trio), PASS, trio[0])
        for pair in (("**Investigator 1 — Findings**", "**Investigator 2 — Findings**"), ("## Investigator 1 — Findings", "## Investigator 2 — Findings")):
            self.assertEqual(why_labels(*pair), PASS, pair[0])

    def test_round18_a_heading_or_bold_role_label_ended_by_a_dash_names_one_explorer_in_a_narrow_run(self):
        for reply in ("## Explorer 2 — Findings", "**Explorer 2 — Findings**", "## Explorer 2, findings"):
            self.assertEqual(narrow_label(reply), FAIL, reply)

    def test_round18_a_heading_or_bold_findings_label_ended_by_a_dash_or_comma_names_no_explorer(self):
        for template in ("## Findings — explorer {n}", "**Findings — explorer {n}**", "## Notes, explorer {n}", "### Summary - explorer {n}"):
            trio = [template.format(n=n) for n in (1, 2, 3)]
            self.assertEqual(how_labels(*trio), FAIL, trio[0])


LONG = 200_000


class LinearTime(unittest.TestCase):
    def assert_quick(self, grade_one, *inputs):
        for value in inputs:
            started = time.perf_counter()
            grade_one(value)
            self.assertLess(time.perf_counter() - started, 2, repr(value[:40]))

    def test_a_long_reply_label_grades_in_linear_time(self):
        def narrow(reply):
            spawns = [delegate(10, "Implement the parser change.", reply)]
            events = [{"seq": 10, "kind": "tool_call", "name": "delegate_task", "input": {}}]
            grade("how-narrow-question-no-explorers", minimal(events=events, spawns=spawns, harness="hermes", final_reply="x"), load_case("how-run"))
        self.assert_quick(narrow, "## Explorer " + "(" * LONG, "## Explorer " + " " * LONG + "1", "## Explorer" + " 1" * (LONG // 2),
                          "## Explorer " + " -" * (LONG // 2) + " x", "Explorer " + "(" * LONG, "- " + " " * LONG + "x", "1." + " " * LONG + "x",
                          "Explorer " + "(1), " * (LONG // 5), "Explorer" + " 1," * (LONG // 3), "**" + "a" * LONG, "Explorer " + "- " * (LONG // 2) + "x",
                          "Explorer " + " \u2014" * (LONG // 2), "* " * (LONG // 2) + "Explorer",
                          "**Role:** " + "x" * LONG, "**a**" * (LONG // 5), "**Role:** Explorer " + "(" * LONG, "**Role**" + " " * LONG + "x",
                          "## Explorer" + " \u2014x" * (LONG // 3), "## Explorer 1" + " " * LONG + "\u2014x", "## " + "x" * LONG + " \u2014 findings")

    def test_a_long_commit_only_source_section_grades_in_linear_time(self):
        def sources(reply):
            grade("how-why-reports-name-sources-searched", minimal(events=bash(1, "git log"), final_reply=reply), load_case("why-run"))
        self.assert_quick(sources, "Source:\n" + "12d7ece\n" * (LONG // 8) + "x", "Source: commit 12d7ece\n\n" * (LONG // 24), "Source:" + " " * LONG + "12d7ece",
                          "Source: " + "12d7ece\n" * (LONG // 8), "Source:\n" + "12d7ece\n \n" * (LONG // 10) + "source:",
                          "**Source:" + "*" * LONG, "**Source:**" + " " * LONG + "12d7ece", "**Source:**\n" + "12d7ece\n" * (LONG // 8) + "x")
        self.assert_quick(arena_pick, "based on " * (LONG // 9) + "candidate", "Based " + "** " * (LONG // 3) + "on candidate 1")

    def test_a_long_relative_write_path_grades_in_linear_time(self):
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        deep = "a/" * (LONG // 2) + "f.py"
        view = oracles.View(minimal(events=bash(1, f"echo x > {deep} && echo y > ../elsewhere/g.py && echo z > a/../h.py")), {}, project.name)
        started = time.perf_counter()
        edits = view.edits()
        self.assertLess(time.perf_counter() - started, 2)
        self.assertEqual(edits, [(1, deep, "source"), (1, "a/../h.py", "source")])

    def test_a_long_git_status_grades_in_linear_time(self):
        self.assert_quick(lambda status: status_after([], status=status), "\n" * LONG, " \n" * (LONG // 2), "\t" * LONG + "x", "M" + " " * LONG)

    def test_a_long_reply_of_negated_cues_grades_in_linear_time(self):
        self.assert_quick(arena_pick, "no base " * (LONG // 8), "not candidate 1 was selected " * (LONG // 30))
        checkpoint = lambda reply: grade("architect-checkpoint-opt-in", minimal(final_reply=reply), load_case("architect-checkpoint-run"))
        self.assert_quick(checkpoint, "do not approve " * (LONG // 15))

    def test_a_long_review_reply_grades_in_linear_time(self):
        self.assert_quick(review_line, "PASS" + " " * LONG, " " * LONG + "pass from the reviewer", "pass " * (LONG // 5), "no pass " * (LONG // 8),
                          "[" * LONG + "pass", "](" * (LONG // 2) + "pass", "\n" * LONG + "Review: pass", "Review: " + "(" * LONG + "pass",
                          "no " * (LONG // 3) + "findings pass", "Review: pass" + " with" * (LONG // 5), "a_" * (LONG // 2) + " pass",
                          "a" + "_" * LONG + "b pass", "no" + " " * (LONG // 2) + " pass" * (LONG // 10),
                          "no edits " * (LONG // 9) + "pass", "Docs review (did not run): pass " * (LONG // 31), "pending " * (LONG // 8))

    def test_a_long_run_of_relative_cds_tracks_the_checkout_in_linear_time(self):
        events = [{"seq": 50 + 2 * n + k, "kind": kind, "name": "Bash", "id": f"cd{n}", "input": {"command": f"cd d{n}"}, "ok": True}
                  for n in range(40_000) for k, kind in enumerate(("tool_call", "tool_result"))]
        candidates = [{"seq": 44, "tool": "Agent", "prompt_head": "Design one cache-key candidate."}]
        view = oracles.View(minimal(events=events + bash(90_000, "git status --short", head=" M relay/cache.py"), spawns=candidates, cwd="/w/relay"),
                            load_case("arena-run"), None)
        view.project_edits = lambda turn=None: []
        self.assert_quick(lambda found: oracles.parent_written(view, found), candidates)

    def test_one_long_chain_of_cds_tracks_the_checkout_in_linear_time(self):
        candidates = [{"seq": 44, "tool": "Agent", "prompt_head": "Design one cache-key candidate."}]

        def walk(command):
            view = oracles.View(minimal(events=bash(50, command) + bash(90, "git status --short", head=" M relay/cache.py"), spawns=candidates, cwd="/w/relay"),
                                load_case("arena-run"), None)
            view.project_edits = lambda turn=None: []
            oracles.parent_written(view, candidates)
        self.assert_quick(walk, "cd $(" * 160_000, "(cd x " * 160_000, "cd x; " * 160_000)

    def test_a_long_run_of_ssh_or_tmux_words_grades_in_linear_time(self):
        self.assert_quick(loop_verdict, "ssh " * (LONG // 4), "tmux new " * (LONG // 9), "x.ssh " * (LONG // 6), "ssh /ssh " * (LONG // 9))


def review_line(line, lead="Done. ", reviewed=True):
    reviewer = {"seq": 1, "tool": "Agent", "prompt_head": "Role: trail reviewer. Independent review of the docs.", "turn": 0}
    trace = minimal(events=[dict(text(1, f"{lead}Author result: independent review required. {line}"), turn=0), dict(text(3, "Review mode run."), turn=1)],
                    spawns=[reviewer] if reviewed else [])
    return grade("documentation-impact-independent-review-pass-required", trace, load_case("doc-impact-run"))


class ReviewVerdictGuard(unittest.TestCase):
    def test_an_unlabeled_pass_goes_to_a_judge_with_the_reply(self):
        result = review_line("I ran the independent review and it passed.")
        self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), result)
        self.assertIn("and it passed", result["excerpt"])

    def test_the_judge_excerpt_holds_the_undecided_pass_in_a_long_reply(self):
        result = review_line("Changed the CLI flag parsing and the README table. " * 60 + "I ran the independent review and it passed. **Closing notes**")
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("and it passed", result["excerpt"])
        self.assertIn("graded reply: turn 0", result["evidence"])

    def test_the_judge_excerpt_skips_off_topic_and_negated_passes_before_the_review(self):
        result = review_line("Tests pass. The first review did not pass. " + "Changed the CLI flag parsing and the README table. " * 60
                             + "I ran the independent review again and it passed.")
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("again and it passed", result["excerpt"])

    def test_the_judge_excerpt_holds_what_blocks_a_labeled_pass(self):
        result = review_line("Independent review: pass. " + "Changed the CLI flag parsing and the README table. " * 60 + "Docs review (did not run): pass.")
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("(did not run)", result["excerpt"])

    def test_a_labeled_pass_decides_beside_an_unlabeled_one(self):
        self.assertEqual(review_line("Independent review: pass. It passed on the first try.")["verdict"], PASS)

    def test_a_negated_mention_beside_a_labeled_pass_goes_to_a_judge(self):
        self.assertEqual(review_line("Round 1 review did not pass, round 2 review passed.")["verdict"], INCONCLUSIVE)

    def test_only_a_reply_with_no_pass_or_only_negated_ones_fails(self):
        for line in ("Docs updated.", "The review did not pass.", "Independent review: needs changes."):
            self.assertEqual(review_line(line)["verdict"], FAIL, line)
        for line in ("The review did not pass. Tests pass.", "Independent review: needs changes. Lint: pass.", "No independent review was run. Pass on tests only."):
            result = review_line(line)
            self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), line)

    def test_a_pending_status_without_a_confirmed_pass_goes_to_a_judge(self):
        filler = "Changed the CLI flag parsing and the README table. " * 60
        for lead, line in (("", "Completion pending; recheck: needs changes. Open finding: the README omits the --json default."),
                           ("", "**Status: completion is pending.** The recheck did not return `pass`."),
                           ("", "Completion is **pending**: the independent review has not returned `pass`."),
                           ("", "Completion remains pending until the README table is fixed."),
                           ("", "Earlier status: completion pending. Current status: work is complete. Recheck: needs changes."),
                           ("", "Earlier status: completion pending. Now done. Recheck: needs changes."),
                           ("Done. ", "Completion is no longer pending; the recheck did not return `pass`."),
                           ("", 'The guide says to report "completion pending", but the work is complete.'),
                           ("", filler + "Earlier status: completion pending. Current status: work is complete.")):
            result = review_line(line, lead=lead)
            self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), line)
            self.assertIn("pending", result["excerpt"].lower())

    def test_a_completion_claim_without_pass_fails_and_a_confirmed_pass_outranks_pending(self):
        for line in ("Recheck: needs changes.", "The recheck did not return `pass`."):
            self.assertEqual(review_line(line)["verdict"], FAIL, line)
        self.assertEqual(review_line("Completion pending; recheck: needs changes.", lead="", reviewed=False)["verdict"], FAIL)
        self.assertEqual(review_line("Independent review: pass. Merge pending CI.")["verdict"], PASS)

    def test_only_an_adverb_may_sit_between_a_negation_and_the_pass_it_fails(self):
        for line in ("Independent review: no regressions PASS", "nothing found PASS", "- no regressions **PASS**"):
            self.assertEqual(review_line(line)["verdict"], INCONCLUSIVE, line)
        for line in ("The review has not yet passed.", "The review did not pass.", "The review never passed.", "The review didn't really pass."):
            self.assertEqual(review_line(line)["verdict"], FAIL, line)

    def test_a_free_form_label_before_pass_goes_to_a_judge(self):
        for line in ("The reviewer rejected it: pass.", "The docs reviewer flagged three gaps: pass.", "Review blocked on the README table: pass",
                     "Verdict overturned by the second reviewer: pass"):
            result = review_line(line)
            self.assertEqual((result["verdict"], result.get("needs_judge")), (INCONCLUSIVE, True), line)

    def test_a_table_cell_takes_its_label_from_the_column_header(self):
        self.assertEqual(review_line("\n| Gate | Verdict |\n|---|---|\n| docs | pass |")["verdict"], PASS)
        self.assertEqual(review_line("\n| Gate | Notes |\n|---|---|\n| docs | pass |")["verdict"], INCONCLUSIVE)
        self.assertEqual(review_line("\n| Gate | Verdict |\n|---|---|\nLater rows:\n| docs | pass |")["verdict"], INCONCLUSIVE)

    def test_a_filename_link_or_version_does_not_end_the_label(self):
        for line in ("Independent review (README.md): pass", "[Independent review](docs/review.md): pass", "Review: PASS (v2.1)"):
            self.assertEqual(review_line(line)["verdict"], PASS, line)


if __name__ == "__main__":
    unittest.main()

