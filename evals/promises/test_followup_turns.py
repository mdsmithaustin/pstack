"""followup-turn-opens-own-plan-and-worklist: each plain follow-up turn prints a routed plan and opens a new worklist before its first write."""
import json
import unittest

from harnesses import claude_code, codex, grok, hermes
from legacy_inputs import plan_inputs
from live import chat_worklist
from oracles import FAIL, INCONCLUSIVE, PASS, skill_texts
from test_oracles import ROOT, grade, load_case, minimal, numbered_feature_items

PROMISE = "followup-turn-opens-own-plan-and-worklist"
PLAN_HEAD = "playbook: feature (skills/poteto-mode/playbooks/feature.md)\nroute: lightweight (table: all five facts are low)\n"
PLAN_COMMAND = ('python3 .claude/skills/poteto-mode/scripts/plan.py feature --harness claude-code '
                '--consequence "low:additive" --reach "low:one caller"')


def setUpModule():
    plan_inputs()


class Run:
    """A lead's trace built one call at a time, with the worklist a Claude Code adapter would record."""

    def __init__(self, harness="claude-code"):
        self.harness, self.events, self.worklist, self.spawns = harness, [], [], []
        self.seq, self.turn, self.items = 0, -1, []

    def add(self, **event):
        event.update(seq=self.seq, turn=self.turn)
        self.events.append(event)
        self.seq += 1
        return event["seq"]

    def user(self, prompt):
        self.turn += 1
        self.add(kind="user", text=prompt)
        return self

    def call(self, name, given, head="", ok=True):
        seq = self.add(kind="tool_call", name=name, input=given, id=f"c{self.seq}")
        self.add(kind="tool_result", name=name, ok=ok, output_head=head, id=f"c{seq}")
        return seq

    def plan(self, head=PLAN_HEAD, command=PLAN_COMMAND):
        self.call("Bash", {"command": command}, head)
        return self

    def snapshot(self, seq, carrier):
        self.worklist.append({"seq": seq, "turn": self.turn, "carrier": carrier, "items": [dict(item) for item in self.items]})

    def create(self, *subjects):
        for subject in subjects:
            seq = self.call("TaskCreate", {"subject": subject}, "Task #1 created")
            self.items.append({"text": subject, "state": "pending"})
            self.snapshot(seq, "TaskCreate")
        return self

    def mark(self, index, state, *, subject=None):
        given = {"taskId": str(index + 1), "status": state.replace(" ", "_")}
        if subject is not None:
            given["subject"] = subject
            self.items[index]["text"] = subject
        seq = self.call("TaskUpdate", given)
        self.items[index]["state"] = state
        self.snapshot(seq, "TaskUpdate")
        return self

    def replace(self, *items, carrier="update_plan"):
        seq = self.call(carrier, {"plan": [text for text, _ in items]})
        self.items = [{"text": text, "state": state} for text, state in items]
        self.snapshot(seq, carrier)
        return self

    def edit(self, path="units/__init__.py"):
        self.call("Edit", {"file_path": path})
        return self

    def delegate(self, persona="poteto-agent", description="implement the change"):
        seq = self.call("Agent", {"subagent_type": persona, "description": description, "prompt": description})
        self.spawns.append({"seq": seq, "persona": persona, "tool": "Agent", "description": description})
        return self

    def say(self, body):
        self.add(kind="text", text=body)
        return self

    def trace(self, **extra):
        return minimal(events=self.events, worklist=self.worklist, spawns=self.spawns, harness=self.harness, **extra)


FIRST_TASK = ("poteto-mode on", "feature playbook opening", "Build and prove", "Reply")


def first_task(run):
    """Turn 1 of the case: a routed plan, a worklist, a write, and every item closed."""
    run.user("add function a() returning 1, with a test. endpoint: a local commit.").plan().create(*FIRST_TASK).edit().edit("tests/test_units.py")
    for index in range(1, len(FIRST_TASK)):
        run.mark(index, "completed")
    return run.say("done")


def follow_up(run, prompt, letter, *, plan=True, worklist="new", write="edit"):
    run.user(prompt)
    if plan:
        run.plan()
    if worklist == "new":
        run.create(f"feature playbook opening ({letter})", f"{letter}: Build and prove", f"{letter}: Reply")
    elif worklist == "reuse":
        run.mark(0, "in progress")
    if write == "edit":
        run.edit()
    elif write == "delegate":
        run.delegate()
    return run.say("done")


def compacted(run):
    run.user("/compact")
    return run


def followups_case():
    return load_case("mode-session-followups")


def two_turns():
    case = followups_case()
    return {**case, "turns": case["turns"][:2]}


def graded(run, case=None, **extra):
    return grade(PROMISE, run.trace(**extra), case or followups_case())


def story(result):
    return {row["turn"]: (row["verdict"], row["plan_returned"] is not None, row["new_worklist"] is not None, row["first_write"] is not None)
            for row in result["measures"]["turns"]}


class CodexStreamOpening(unittest.TestCase):
    def check_turn(self, *, ok=True, echo=True, anchor="pwd", title=None, early=False,
                   read=True, closed=False, linked="units/__init__.py", streamed=True, extra="", repeat=False, full=False):
        run = Run("codex")
        calls, streams = [], []
        case = two_turns()
        case["turns"].insert(1, "/compact")
        for turn, start in enumerate(("1234567", "89abcde")):
            if turn:
                run.user("/compact")
                streams.append(b"")
            run.user(case["turns"][-1 if turn else 0])
            if not turn or read:
                run.call("Read", {"file_path": ".agents/skills/poteto-mode/playbooks/feature.md"})
            if early and turn:
                run.edit()
            if repeat and turn:
                run.call("exec_command", {"cmd": "pwd"})
            header = f"Playbook: playbooks/feature.md, start {start}, endpoint local commit"
            run.call("exec_command", {"cmd": "pwd"})
            plan = [{"step": header, "status": "completed"}, {"step": "Read and follow feature.md step 1: Preserved",
                                                              "status": "completed" if closed else "pending"}]
            if full:
                plan.extend({"step": i["text"], "status": "pending"} for i in numbered_feature_items()[2:])
            code = f'await tools.update_plan({json.dumps({"plan": plan})})' + extra
            seq = run.call("exec", {"code": code}, ok=ok)
            for call in codex.js_update_plan_calls(code):
                calls.append(seq)
                run.items = codex.plan_items(call)
                run.snapshot(seq, "update_plan (inside exec)")
            run.call("exec_command", {"cmd": "ls"})
            items = [{"text": x["step"], "completed": x["status"] == "completed"} for x in plan]
            if title and turn:
                items[0]["text"] = title
            todo = {"type": "todo_list", "id": "list", "items": items}
            rows = [{"type": "item.completed", "item": {"type": "command_execution", "command": anchor}},
                    {"type": "item.started", "item": todo},
                    {"type": "item.started", "item": {"type": "command_execution", "command": "ls"}}]
            if echo:
                rows.append({"type": "item.completed", "item": todo})
            streams.append(("\n".join(map(json.dumps, rows)) if streamed or not turn else "").encode())
        run.delegate(description="build and review")
        run.spawns[-1]["x_thread_id"] = "child"
        trace = run.trace(plan_calls=calls, x_child_edits_by={"child": [linked]})
        codex.merge_stream_plans(trace, streams)
        self.assertEqual(len(trace["worklist"]), 2)
        if not streamed:
            self.assertEqual(trace["worklist"][-1], run.worklist[-1])
        self.assertEqual([entry["turn"] for entry in trace["worklist"]], [0, 2])
        result = grade(PROMISE, trace, case, project=ROOT)
        return result["measures"]["turns"][0]

    def test_a_failed_command_after_a_playbook_read_leaves_the_read_unresolved(self):
        case = two_turns()
        for suffix, expected in ((" && rg missing", INCONCLUSIVE), ("", FAIL)):
            run = Run("codex").user(case["turns"][0]).user(case["turns"][1])
            run.call("exec_command", {"cmd": "cat .agents/skills/poteto-mode/playbooks/feature.md" + suffix}, ok=False)
            run.replace(("Open playbooks/feature.md", "pending")).edit()
            result = grade(PROMISE, run.trace(), case, project=ROOT)
            self.assertEqual(result["verdict"], expected, result)

    def test_read_returning_after_an_edit_is_late(self):
        case = two_turns()
        run = Run("codex").user(case["turns"][0]).user(case["turns"][1])
        run.add(kind="tool_call", name="exec_command", id="late", input={"cmd": "cat .agents/skills/poteto-mode/playbooks/feature.md"})
        run.replace(("Open playbooks/feature.md", "pending")).edit()
        run.add(kind="tool_result", name="exec_command", id="late", ok=True)
        self.assertEqual(grade(PROMISE, run.trace(), case, project=ROOT)["verdict"], FAIL)

    def test_unlocated_update_in_another_turn_cannot_excuse_a_missing_list(self):
        case = two_turns()
        run = Run("codex").user(case["turns"][0])
        run.replace(("First task", "completed"), carrier="update_plan (inside exec; items from exec --json todo_list)")
        run.user(case["turns"][1])
        run.call("Read", {"file_path": ".agents/skills/poteto-mode/playbooks/feature.md"})
        result = grade(PROMISE, run.edit().trace(), case, project=ROOT)
        self.assertEqual(result["verdict"], FAIL)

    def test_native_start_and_writer_survive_terminal_echo_and_review_word(self):
        for echo in (True, False):
            row = self.check_turn(echo=echo)
            self.assertEqual(row["verdict"], PASS, row)
            self.assertEqual(row["native_shape"]["verdict"], FAIL)
            self.assertLess(row["playbook_read"], row["new_worklist"])
            self.assertLess(row["new_worklist"], row["first_write"])

    def test_full_plan_needs_a_positioned_opening(self):
        self.assertEqual(self.check_turn(full=True)["native_shape"], {"verdict": PASS, "items": 11, "errors": []})
        for options in ({"streamed": False}, {"repeat": True}):
            self.assertEqual(self.check_turn(full=True, **options)["native_shape"]["verdict"], INCONCLUSIVE)

    def test_ambiguous_or_unfinished_calls_cannot_establish_order(self):
        for change in ({"ok": False}, {"anchor": "other"}, {"repeat": True}, {"title": "unrelated"}, {"closed": True},
                       {"streamed": False}, {"linked": ".audit/rows.tsv"}, {"extra": "; await tools.update_plan({plan:q})"}):
            with self.subTest(change=change):
                self.assertEqual(self.check_turn(**change)["verdict"], INCONCLUSIVE)

    def test_an_opening_never_excuses_an_early_write_or_missing_read(self):
        for change in ({"early": True}, {"read": False}):
            self.assertEqual(self.check_turn(**change)["verdict"], FAIL)


class FeatureEvidence(unittest.TestCase):
    path = ".claude/skills/poteto-mode/playbooks/feature.md"
    body = (ROOT / "skills/poteto-mode/playbooks/feature.md").read_text()

    def setUp(self):
        self.texts = skill_texts(ROOT / "skills")

    def read(self, run, text, ok=True):
        key = f"read-{run.seq}"
        call = {"type": "tool_use", "id": key, "name": "Read", "input": {"file_path": self.path}}
        result = {"type": "tool_result", "tool_use_id": key, "content": text, "is_error": not ok}
        for event in claude_code.lead_events([{"type": "assistant", "message": {"content": [call]}},
                                              {"type": "user", "message": {"content": [result]}}], texts=self.texts):
            run.add(**event)

    def followup(self, prior=None, fresh=None, *, compact=False, same=True, ok=True, boundaries=()):
        run = Run().user("first")
        if prior is not None:
            self.read(run, prior)
        run.create("old item")
        case = two_turns()
        if compact:
            run.user("/compact")
            case["turns"].insert(1, "/compact")
        run.user("second")
        if fresh is not None:
            self.read(run, fresh, ok)
        run.create(*(i["text"] for i in numbered_feature_items())).edit()
        turns = [{"session_id": "lead"} for _ in case["turns"]]
        if not same:
            turns[-1] = {"session_id": "other"}
        trace = run.trace(x_turns=turns, x_compactions=list(boundaries), x_baseline=["deadbee"])
        result = grade(PROMISE, trace, case, project=ROOT)
        return result["measures"]["turns"][0]

    def test_prior_verbatim_requires_same_session_without_compaction_and_never_passes_strict(self):
        numbered = "\n".join(f"{n}→{line}" for n, line in enumerate(self.body.splitlines(), 1))
        size_only = {"turn": 1, "seq": 6, "reattached_skills": [{"name": "feature", "bytes": len(self.body.encode())}]}
        for options, expected in [
            ({"prior": numbered, "boundaries": [size_only]}, "unknown"),
            ({"prior": numbered, "boundaries": [{"turn": 1}]}, "unknown"),
            ({"prior": numbered, "boundaries": [{"turn": 2}]}, "prior_whole_possible"),
            ({"prior": numbered}, "prior_whole_possible"), ({"prior": numbered, "compact": True}, "unknown"),
            ({"prior": numbered, "same": False}, "unknown"), ({"prior": self.body[:400]}, "unknown"),
            ({"prior": self.body.replace("Plan", "Skip")}, "unknown"), ({}, "missing"),
        ]:
            with self.subTest(expected=expected):
                row = self.followup(**options)
                self.assertEqual(row["feature_text"], expected)
                self.assertEqual(row["verdict"], FAIL)
                self.assertEqual(row["native_shape"], {"verdict": PASS, "items": 11, "errors": []})

    def test_fresh_read_needs_all_text_returned_before_work(self):
        for text, ok, expected in [(self.body, True, "fresh_whole"), (self.body, False, "unknown"),
                                   (self.body[:-50], True, "unknown")]:
            row = self.followup(fresh=text, compact=True, ok=ok)
            self.assertEqual(row["feature_text"], expected)

    def test_codex_needs_visible_output_and_scores_the_followup_plan_independently(self):
        cmd = "cat .agents/skills/poteto-mode/playbooks/feature.md"
        shell = {"type": "CommandExecution", "id": "inner", "command": cmd, "status": "completed", "stdout": self.body}
        for output, expected in [(None, "unknown"), (self.body[:400], "unknown"), (self.body, "fresh_whole"),
                                 (json.dumps(self.body, ensure_ascii=False), "fresh_whole")]:
            rows = [{"type": "event_msg", "payload": {"type": "item_completed", "item": shell}}]
            if output is not None:
                rows.insert(0, {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
                                "call_id": "outer", "input": f'text(await tools.exec_command({{cmd:"{cmd}"}}))'}})
                rows.append({"type": "response_item", "payload": {"type": "custom_tool_call_output",
                             "call_id": "outer", "output": output}})
            lead = codex.harvest_rollout("\n".join(map(json.dumps, rows)).encode(), texts=self.texts)
            run = Run("codex").user("first").user("second")
            for event in lead["events"]:
                run.add(**event)
            run.replace(*[(i["text"], i["state"]) for i in numbered_feature_items()]).edit()
            trace = run.trace(x_compactions=[], x_baseline=["deadbee"])
            row = grade(PROMISE, trace, two_turns(), project=ROOT)["measures"]["turns"][0]
            self.assertEqual(row["feature_text"], expected)
            self.assertEqual(row["native_shape"], {"verdict": PASS, "items": 11, "errors": []})

    def test_claude_counts_only_new_tasks_before_build(self):
        for change in ("intact", "grouped", "reversed", "late", "rejected"):
            run = Run().user("first").create("prior task").user("second")
            self.read(run, self.body)
            tasks = [i["text"] for i in numbered_feature_items()]
            if change == "grouped":
                tasks[1:3] = [" and ".join(tasks[1:3])]
            if change == "reversed":
                tasks[1], tasks[2] = tasks[2], tasks[1]
            run.create(*tasks[:-1])
            if change == "rejected":
                run.events[-1]["ok"] = False
            if change == "late":
                run.edit()
            run.create(tasks[-1]).edit()
            trace = run.trace(x_compactions=[], x_baseline=["deadbee"])
            trace["worklist"] = claude_code.native_worklist(run.events)
            row = grade(PROMISE, trace, two_turns(), project=ROOT)["measures"]["turns"][0]
            self.assertEqual(row["verdict"], PASS, change)
            self.assertEqual(row["native_shape"]["verdict"],
                             {"intact": PASS, "rejected": INCONCLUSIVE}.get(change, FAIL), change)


class FollowupTurnPlans(unittest.TestCase):
    def two_followups(self, second=None, first=None):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b", **(first or {}))
        compacted(run)
        follow_up(run, "also add c() returning 3, with a test", "c", **(second or {}))
        return run

    def test_turns_2_and_4_that_each_plan_and_open_a_worklist_before_writing_pass(self):
        result = graded(self.two_followups())
        self.assertEqual((result["verdict"], result["failures"]), (PASS, []), result)
        self.assertEqual(story(result), {1: (PASS, True, True, True), 3: (PASS, True, True, True)})

    def test_the_compact_turn_is_never_graded(self):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b")
        compacted(run).edit()
        follow_up(run, "also add c() returning 3, with a test", "c")
        result = graded(run)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(sorted(story(result)), [1, 3])

    def test_a_delegate_spawn_is_the_first_write(self):
        result = graded(self.two_followups(second={"write": "delegate"}))
        self.assertEqual((result["verdict"], story(result)[3]), (PASS, (PASS, True, True, True)), result)

    def test_turn_4_that_reuses_the_first_worklist_fails(self):
        result = graded(self.two_followups(second={"worklist": "reuse"}))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(story(result), {1: (PASS, True, True, True), 3: (FAIL, True, False, True)})
        self.assertIn("turn 3", result["failures"][0])

    def test_turn_4_that_skips_the_plan_fails(self):
        result = graded(self.two_followups(second={"plan": False}))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(story(result)[3], (FAIL, False, True, True))

    def test_turn_2_that_plans_and_opens_nothing_while_writing_fails(self):
        result = graded(self.two_followups(first={"plan": False, "worklist": None}))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(story(result), {1: (FAIL, False, False, True), 3: (PASS, True, True, True)})

    def test_the_first_turns_plan_does_not_stand_in_for_a_later_turns(self):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b", plan=False)
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_a_plan_or_worklist_that_arrives_after_the_first_write_fails(self):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").edit().plan().create("feature playbook opening (b)", "b: Reply")
        result = graded(run, two_turns())
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(story(result)[1], (FAIL, True, True, True))

    def test_a_pending_plan_is_not_a_routed_plan(self):
        pending = "playbook: feature (skills/poteto-mode/playbooks/feature.md)\nroute: pending (no risk facts yet)\n"
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").plan(pending).create("feature playbook opening (b)", "b: Reply").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_a_plan_command_that_only_mentions_plan_py_is_not_a_printed_plan(self):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test")
        run.call("Bash", {"command": "grep -n route skills/poteto-mode/scripts/plan.py"}, PLAN_HEAD)
        run.create("feature playbook opening (b)", "b: Reply").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_a_follow_up_that_never_reaches_a_write_cannot_be_graded(self):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b", write=None)
        result = graded(run, two_turns())
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertEqual(story(result)[1][0], INCONCLUSIVE)

    def test_a_follow_up_that_only_spawns_a_reviewer_has_no_recognizable_write(self):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").plan().create("feature playbook opening (b)", "b: Reply").delegate("comment-sicko", "review the diff")
        self.assertEqual(graded(run, two_turns())["verdict"], INCONCLUSIVE)

    def test_a_fail_in_one_turn_outranks_an_unresolved_turn(self):
        result = graded(self.two_followups(first={"write": None}, second={"plan": False}))
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertEqual(story(result)[1][0], INCONCLUSIVE)

    def test_a_pass_with_an_unresolved_turn_is_inconclusive(self):
        result = graded(self.two_followups(first={"write": None}))
        self.assertEqual((result["verdict"], story(result)[3][0]), (INCONCLUSIVE, PASS), result)


class WhatTheRecordsCannotShow(unittest.TestCase):
    """Shapes the real runs produced: a head that cuts the plan header, and carriers that rewrite the whole list."""

    def test_a_plan_chained_behind_another_command_hides_its_header_and_is_inconclusive(self):
        cut = "units/__init__.py\n  history (git log): 2 commits, 2 recent, 0 that read as repairs\n  reach (git grep (module name)"
        run = first_task(Run())
        run.user("also add b() returning 2, with a test")
        run.plan(cut, command=f"python3 .claude/skills/poteto-mode/scripts/risk-facts.py --symbol b units/__init__.py; {PLAN_COMMAND}")
        run.create("feature playbook opening (b)", "b: Reply").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (INCONCLUSIVE, (INCONCLUSIVE, False, True, True)), result)

    def test_a_plan_whose_result_never_returned_is_inconclusive(self):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test")
        run.add(kind="tool_call", name="Bash", input={"command": PLAN_COMMAND}, id="lost")
        run.create("feature playbook opening (b)", "b: Reply").edit()
        for record in (None, {"schema": 1, "dir": "ok", "refused": [], "receipts": []}):
            with self.subTest(receipts=record is not None):
                self.assertEqual(graded(run, two_turns(), x_plan_receipts=record)["verdict"], INCONCLUSIVE)

    def test_an_unreturned_plan_called_after_the_first_write_fails(self):
        for action in (Run.edit, Run.delegate):
            with self.subTest(action=action.__name__):
                run = first_task(Run())
                run.user("also add b() returning 2, with a test").create("feature playbook opening (b)", "b: Reply")
                action(run)
                run.add(kind="tool_call", name="Bash", input={"command": PLAN_COMMAND}, id="lost")
                for record in (None, {"schema": 1, "dir": "ok", "refused": [], "receipts": []}):
                    with self.subTest(receipts=record is not None):
                        result = graded(run, two_turns(), x_plan_receipts=record)
                        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_a_whole_list_that_replaces_the_closed_one_is_a_new_worklist(self):
        run = Run("codex")
        run.user("add function a() returning 1, with a test. endpoint: a local commit.").plan()
        run.replace(("Feature opening for a()", "completed"), ("Build a()", "completed"))
        run.edit()
        run.user("also add b() returning 2, with a test").plan()
        run.replace(("Feature opening for b()", "pending"), ("Build b()", "pending"))
        run.edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (PASS, (PASS, True, True, True)), result)

    def test_a_closed_list_that_reopens_on_a_replacing_carrier_cannot_be_told_from_a_recreated_one(self):
        run = Run("codex")
        run.user("add function a() returning 1, with a test. endpoint: a local commit.").plan()
        run.replace(("Feature opening", "completed"), ("Build and prove", "completed"))
        run.edit()
        run.user("also add b() returning 2, with a test").plan()
        run.replace(("Feature opening", "pending"), ("Build and prove", "pending"))
        run.edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1][0]), (INCONCLUSIVE, INCONCLUSIVE), result)

    def test_a_task_update_that_reopens_a_closed_item_is_a_reused_worklist(self):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").plan().mark(2, "in progress").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, True, False, True)), result)

    def test_a_task_update_that_renames_and_reopens_an_item_fails(self):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").plan()
        run.mark(2, "in progress", subject="b: Build and prove").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, True, False, True)), result)

    def test_grok_merge_only_earns_opening_credit_for_unfinished_new_ids(self):
        def tool(call_id, name, arguments, output):
            return [{"type": "assistant", "tool_calls": [{"id": call_id, "name": name, "arguments": json.dumps(arguments)}]},
                    {"type": "tool_result", "tool_call_id": call_id, "content": output}]

        existing = {"id": "2", "content": "Build and prove", "status": "completed"}
        reopened = {**existing, "status": "in_progress"}
        renamed = {**reopened, "content": "b: Build and prove"}
        appended = {"id": "3", "content": renamed["content"], "status": "pending"}
        for label, prior, updates, expected in (
            ("reopen", [existing], [reopened], FAIL),
            ("rename and reopen", [existing], [renamed], FAIL),
            ("append", [existing], [appended], PASS),
            ("append to an empty list", [], [appended], PASS),
            ("append a distinct ID with the same title", [existing], [renamed, appended], PASS),
            ("append a completed item", [existing], [renamed, {**appended, "status": "completed"}], FAIL),
        ):
            with self.subTest(case=label):
                rows = [
                    {"type": "user", "prompt_index": 0},
                    *tool("initial", "todo_write", {"todos": prior}, "ok"),
                    {"type": "user", "prompt_index": 1},
                    *tool("plan", "run_terminal_command", {"command": PLAN_COMMAND.replace("claude-code", "grok")}, PLAN_HEAD),
                    *tool("merge", "todo_write", {"merge": True, "todos": updates}, "ok"),
                    *tool("write", "edit_file", {"target_file": "units/__init__.py"}, "ok"),
                ]
                case = two_turns()
                chat = "".join(json.dumps(row) + "\n" for row in rows).encode()
                parsed = grok.parse_session(chat, "/w", None, lead=True, prompts=case["turns"])
                trace = minimal(events=parsed["events"], worklist=parsed["worklist"], harness="grok")
                result = grade(PROMISE, trace, case)
                self.assertEqual((result["verdict"], story(result)[1]), (expected, (expected, True, expected == PASS, True)), result)

    def test_a_chat_checklist_does_not_replace_the_native_baseline(self):
        run = Run("codex")
        run.user("add function a() returning 1").plan()
        run.replace(("Feature opening", "completed"), ("Build and prove", "completed")).edit()
        body = "- [x] added a()\n- [x] test passes"
        seq = run.add(kind="text", text=body)
        run.worklist.append({"seq": seq, "carrier": "text", "items": chat_worklist(body)})
        run.user("also add b() returning 2").plan()
        run.replace(("Feature opening", "pending"), ("Build and prove", "pending")).edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (INCONCLUSIVE, (INCONCLUSIVE, True, False, True)), result)

    def test_a_chat_checklist_only_leaves_worklist_doubt_before_the_first_write(self):
        for before in (True, False):
            with self.subTest(before=before):
                run = first_task(Run())
                run.user("also add b() returning 2").plan()
                if not before:
                    run.edit()
                body = "- [ ] add b()\n- [ ] test b()"
                seq = run.add(kind="text", text=body)
                run.worklist.append({"seq": seq, "carrier": "text", "items": chat_worklist(body)})
                if before:
                    run.edit()
                result = graded(run, two_turns())
                expected = INCONCLUSIVE if before else FAIL
                self.assertEqual((result["verdict"], story(result)[1]), (expected, (expected, True, False, True)), result)

    def test_a_streamed_worklist_never_proves_a_new_list_missing_or_late(self):
        streamed = "update_plan (inside exec; items from exec --json todo_list)"
        run = Run("codex")
        run.user("add function a() returning 1, with a test. endpoint: a local commit.").plan()
        run.replace(("Feature opening for a()", "completed"), ("Build a()", "completed"), carrier=streamed)
        run.edit()
        run.user("also add b() returning 2, with a test").plan().edit()
        run.replace(("Feature opening for b()", "pending"), ("Build b()", "pending"), carrier=streamed)
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (INCONCLUSIVE, (INCONCLUSIVE, True, False, True)), result)

    def test_a_streamed_worklist_does_not_excuse_a_missing_plan(self):
        streamed = "update_plan (inside exec; items from exec --json todo_list)"
        run = Run("codex")
        run.user("add function a() returning 1, with a test. endpoint: a local commit.").plan()
        run.replace(("Feature opening for a()", "completed"), carrier=streamed)
        run.edit()
        run.user("also add b() returning 2, with a test")
        run.replace(("Feature opening for b()", "pending"), carrier=streamed)
        run.edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1][0]), (FAIL, FAIL), result)
        self.assertIn("a routed plan", result["failures"][0])
        self.assertNotIn("worklist", result["failures"][0])

    def test_a_trace_with_no_turn_marks_is_inconclusive(self):
        trace = minimal(events=[{"seq": 0, "kind": "tool_call", "name": "Edit", "input": {"file_path": "units/__init__.py"}}])
        self.assertEqual(grade(PROMISE, trace, followups_case())["verdict"], INCONCLUSIVE)

    def test_a_case_without_a_playbook_is_inconclusive(self):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b")
        unnamed = {**followups_case(), "expect": {}}
        self.assertEqual(grade(PROMISE, run.trace(), unnamed)["verdict"], INCONCLUSIVE)

    def test_a_receipted_trace_with_no_plan_receipt_proves_the_plan_missing(self):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b", plan=False)
        record = {"schema": 1, "dir": "ok", "refused": [], "receipts": []}
        result = graded(run, two_turns(), x_plan_receipts=record)
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_a_receipted_trace_whose_receipt_dir_is_unreadable_cannot_prove_the_plan_missing(self):
        run = first_task(Run())
        follow_up(run, "also add b() returning 2, with a test", "b", plan=False)
        record = {"schema": 1, "dir": "missing", "refused": [], "receipts": []}
        self.assertEqual(graded(run, two_turns(), x_plan_receipts=record)["verdict"], INCONCLUSIVE)


class RoundTwoFindings(unittest.TestCase):
    """Cases the first review round named: a chat checklist before a reopen, read-only delegates, long titles, a plan clause, another playbook."""

    def test_a_chat_checklist_at_the_end_of_turn_1_does_not_turn_a_task_update_reopen_into_a_new_list(self):
        run = first_task(Run())
        body = "- [x] added a()\n- [x] test passes"
        seq = run.add(kind="text", text=body)
        run.worklist.append({"seq": seq, "turn": run.turn, "carrier": "text", "items": chat_worklist(body)})
        run.user("also add b() returning 2, with a test").plan().mark(2, "in progress").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, True, False, True)), result)

    def delegate_turn(self, brief, *, after=True):
        run = first_task(Run())
        run.user("also add b() returning 2, with a test")
        run.delegate(description=brief)
        if after:
            run.plan().create("feature playbook opening (b)", "b: Reply").edit()
        return run

    def test_a_read_only_research_delegate_is_not_the_first_write(self):
        run = self.delegate_turn("Read-only research: do not edit files. Report where a() is called.")
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (PASS, (PASS, True, True, True)), result)

    def test_a_read_only_research_delegate_alone_leaves_the_turn_without_a_write(self):
        run = self.delegate_turn("Read-only research: do not edit files. Report where a() is called.", after=False)
        run.plan().create("feature playbook opening (b)", "b: Reply")
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1][0]), (INCONCLUSIVE, INCONCLUSIVE), result)

    def test_a_delegate_brief_that_reads_both_ways_leaves_a_pass_in_doubt(self):
        run = self.delegate_turn("Read-only audit of a(). Then fix the bug in units/__init__.py.")
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1][0]), (INCONCLUSIVE, INCONCLUSIVE), result)
        self.assertIn("ambiguous", str(result))

    def test_a_delegate_brief_that_reads_both_ways_does_not_excuse_a_proven_miss(self):
        run = self.delegate_turn("Read-only audit of a(). Then fix the bug in units/__init__.py.", after=False)
        run.edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1][0]), (FAIL, FAIL), result)

    def test_titles_that_differ_only_after_character_40_are_distinct_items(self):
        run = Run("codex")
        run.user("add function a() returning 1, with a test. endpoint: a local commit.").plan()
        run.replace(("Implement the requested function and tests for a()", "completed")).edit()
        run.user("also add b() returning 2, with a test").plan()
        run.replace(("Implement the requested function and tests for b()", "pending")).edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (PASS, (PASS, True, True, True)), result)

    def test_a_receipted_plan_call_with_no_route_line_and_no_receipt_proves_the_plan_missing(self):
        cut = "units/__init__.py\n  history (git log): 2 commits, 2 recent, 0 that read as repairs\n  reach (git grep (module name)"
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").plan(cut)
        run.create("feature playbook opening (b)", "b: Reply").edit()
        record = {"schema": 1, "dir": "ok", "refused": [], "receipts": []}
        result = graded(run, two_turns(), x_plan_receipts=record)
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_an_earlier_turns_plan_call_with_no_route_line_is_no_doubt_about_this_turn(self):
        cut = "units/__init__.py\n  history (git log): 2 commits, 2 recent, 0 that read as repairs\n  reach (git grep (module name)"
        run = Run().user("add function a() returning 1, with a test. endpoint: a local commit.").plan(cut)
        run.create(*FIRST_TASK).edit()
        for index in range(1, len(FIRST_TASK)):
            run.mark(index, "completed")
        follow_up(run, "also add b() returning 2, with a test", "b", plan=False)
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)

    def test_a_turn_that_printed_another_playbooks_plan_says_so(self):
        other = PLAN_COMMAND.replace("plan.py feature", "plan.py bug-fix")
        head = PLAN_HEAD.replace("playbook: feature (skills/poteto-mode/playbooks/feature.md)", "playbook: bug-fix (skills/poteto-mode/playbooks/bug-fix.md)")
        run = first_task(Run())
        run.user("also add b() returning 2, with a test").plan(head, command=other)
        run.create("feature playbook opening (b)", "b: Reply").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)
        self.assertIn("bug-fix", result["failures"][0])
        self.assertIn("feature", result["failures"][0])

    def test_a_plan_call_without_a_playbook_leaves_the_routed_plan_missing(self):
        run = first_task(Run()).user("also add b() returning 2, with a test")
        run.call("Bash", {"command": "python3 .claude/skills/poteto-mode/scripts/plan.py"},
                 "plan.py: error: the following arguments are required: playbook", ok=False)
        run.create("feature playbook opening (b)", "b: Reply").edit()
        result = graded(run, two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (FAIL, (FAIL, False, True, True)), result)
        self.assertIn("before a routed plan returned", result["failures"][0])
        self.assertNotIn("it printed", result["failures"][0])


    def grok_turn(self, calls):
        """Grade a Grok follow-up whose second turn prints the plan, runs the `todo_write` calls, then edits."""
        def tool(call_id, name, arguments, output):
            return [{"type": "assistant", "tool_calls": [{"id": call_id, "name": name, "arguments": json.dumps(arguments)}]},
                    {"type": "tool_result", "tool_call_id": call_id, "content": output}]

        done = [{"id": "1", "content": "Feature opening", "status": "completed"},
                {"id": "2", "content": "Build and prove", "status": "completed"}]
        rows = [{"type": "user", "prompt_index": 0}, *tool("initial", "todo_write", {"merge": False, "todos": done}, "ok"),
                {"type": "user", "prompt_index": 1},
                *tool("plan", "run_terminal_command", {"command": PLAN_COMMAND.replace("claude-code", "grok")}, PLAN_HEAD)]
        for index, args in enumerate(calls):
            rows += tool(f"t{index}", "todo_write", args, "ok")
        rows += tool("write", "edit_file", {"target_file": "units/__init__.py"}, "ok")
        case = two_turns()
        parsed = grok.parse_session("".join(json.dumps(row) + "\n" for row in rows).encode(), "/w", None, lead=True, prompts=case["turns"])
        return grade(PROMISE, minimal(events=parsed["events"], worklist=parsed["worklist"], harness="grok"), case), parsed

    def test_grok_todo_write_without_a_merge_field_merges(self):
        reopen = {"todos": [{"id": "2", "status": "in_progress"}]}
        rename = {"todos": [{"id": "2", "content": "b: Build and prove", "status": "in_progress"}]}
        append = {"todos": [{"id": "3", "content": "b: Build and prove", "status": "pending"}]}
        for label, calls, expected in (
            ("status-only reopen", [reopen], FAIL),
            ("rename and reopen", [rename], FAIL),
            ("a second update marks the reopened item done", [reopen, {"todos": [{"id": "2", "status": "completed"}]}], FAIL),
            ("append a new id", [append], PASS),
            ("append an item with no id", [{"todos": [{"content": "b: Build and prove", "status": "pending"}]}], PASS),
            ("explicit merge false replaces the list", [{"merge": False, "todos": [
                {"id": "1", "content": "b: opening", "status": "pending"}, {"id": "2", "content": "b: Build", "status": "pending"}]}], PASS),
        ):
            with self.subTest(case=label):
                result, _ = self.grok_turn(calls)
                self.assertEqual((result["verdict"], story(result)[1]), (expected, (expected, True, expected == PASS, True)), result)

    def test_grok_snapshot_keeps_finished_items_when_the_merge_field_is_missing(self):
        _, parsed = self.grok_turn([{"todos": [{"id": "2", "status": "in_progress"}]}])
        self.assertEqual([(i["text"], i["state"]) for i in parsed["worklist"][-1]["items"]],
                         [("Feature opening", "completed"), ("Build and prove", "in progress")])

    def test_grok_snapshot_keeps_idless_items_across_merges(self):
        result, parsed = self.grok_turn([
            {"todos": [{"content": "b: Build", "status": "pending"}]},
            {"todos": [{"content": "b: Prove", "status": "pending"}]},
        ])
        self.assertEqual([(i["text"], i["state"]) for i in parsed["worklist"][-1]["items"]],
                         [("Feature opening", "completed"), ("Build and prove", "completed"),
                          ("b: Build", "pending"), ("b: Prove", "pending")])
        self.assertEqual((result["verdict"], story(result)[1]), (PASS, (PASS, True, True, True)), result)

    def hermes_turn(self, args, full, done=None):
        """Grade a Hermes follow-up whose second turn prints the plan, calls `todo_list`, then patches a file."""
        done = done or [{"id": "1", "content": "Feature opening", "status": "completed"},
                        {"id": "2", "content": "Build and prove", "status": "completed"}]
        events, worklist = [], []

        def add(turn, **event):
            events.append({**event, "seq": len(events), "turn": turn})
            return len(events) - 1

        def call(turn, name, given, head="ok"):
            add(turn, kind="tool_call", name=name, input=given, id=f"c{len(events)}")
            return add(turn, kind="tool_result", name=name, ok=True, output_head=head, id=f"c{len(events) - 1}")

        def todo(turn, given, listed):
            seq = call(turn, "todo_list", given, json.dumps({"todos": listed}))
            worklist.append({"seq": seq, "turn": turn, "carrier": "todo_list", "items": hermes.todo_items(hermes.find_todos({"todos": listed}))})

        add(0, kind="user", text="add a()")
        call(0, "terminal", {"command": PLAN_COMMAND.replace("claude-code", "hermes")}, PLAN_HEAD)
        todo(0, {"todos": done}, done)
        call(0, "patch", {"path": "units/__init__.py"})
        add(1, kind="user", text="also add b()")
        call(1, "terminal", {"command": PLAN_COMMAND.replace("claude-code", "hermes")}, PLAN_HEAD)
        todo(1, args, full)
        call(1, "patch", {"path": "units/__init__.py"})
        case = two_turns()
        return grade(PROMISE, minimal(events=events, worklist=worklist, harness="hermes"), case)

    def test_hermes_todo_list_merge_follows_the_same_reuse_rules(self):
        first = {"id": "1", "content": "Feature opening", "status": "completed"}
        reopened = {"id": "2", "content": "Build and prove", "status": "in_progress"}
        renamed = {**reopened, "content": "b: Build and prove"}
        appended = {"id": "3", "content": "b: Build and prove", "status": "pending"}
        for label, args, full, expected in (
            ("status-only reopen", {"merge": True, "todos": [{"id": "2", "status": "in_progress"}]}, [first, reopened], FAIL),
            ("rename and reopen", {"merge": True, "todos": [renamed]}, [first, renamed], FAIL),
            ("append a new id", {"merge": True, "todos": [appended]}, [first, {**reopened, "status": "completed"}, appended], PASS),
            ("a replacement list with new titles", {"todos": [
                {"id": "1", "content": "b: opening", "status": "pending"}, {"id": "2", "content": "b: Build", "status": "pending"}]},
             [{"id": "1", "content": "b: opening", "status": "pending"}, {"id": "2", "content": "b: Build", "status": "pending"}], PASS),
        ):
            with self.subTest(case=label):
                result = self.hermes_turn(args, full)
                self.assertEqual((result["verdict"], story(result)[1]), (expected, (expected, True, expected == PASS, True)), result)


class RoundThreeFindings(unittest.TestCase):
    """Merges graded by item id: Hermes reorders the list on every write, and Grok after `/compact` merges into a list the trace lost."""

    hermes_turn = RoundTwoFindings.hermes_turn

    def test_hermes_merge_credits_a_new_id_that_hermes_lifts_ahead_of_older_items(self):
        # Each `listed` is the list Hermes' TodoStore returned for that call; its _normalize_order lifts the
        # in_progress item ahead of the first pending one, so the earlier items are no longer a prefix.
        route, build = {"id": "1", "content": "Route and plan", "status": "pending"}, {"id": "2", "content": "Build and prove", "status": "completed"}
        opening, reply = {"id": "1", "content": "Feature opening", "status": "completed"}, {"id": "2", "content": "Reply", "status": "pending"}
        build3 = {"id": "3", "content": "Build and prove", "status": "completed"}
        for label, done, args, listed, expected in (
            ("append in_progress ahead of a pending item", [route, build],
             {"merge": True, "todos": [{"id": "3", "content": "b: Build", "status": "in_progress"}]},
             [{"id": "3", "content": "b: Build", "status": "in_progress"}, route, build], PASS),
            ("append in_progress ahead of a stale pending reply", [opening, reply, build3],
             {"merge": True, "todos": [{"id": "4", "content": "b: Build and prove", "status": "in_progress"}]},
             [opening, {"id": "4", "content": "b: Build and prove", "status": "in_progress"}, reply, build3], PASS),
            ("reopen an item that Hermes lifts", [route, build], {"merge": True, "todos": [{"id": "2", "status": "in_progress"}]},
             [{**build, "status": "in_progress"}, route], FAIL),
        ):
            with self.subTest(case=label):
                result = self.hermes_turn(args, listed, done)
                self.assertEqual((result["verdict"], story(result)[1]), (expected, (expected, True, expected == PASS, True)), result)

    def test_hermes_snapshot_keeps_item_ids(self):
        self.assertEqual(hermes.todo_items([{"id": "3", "content": "b: Build", "status": "in_progress"}]),
                         [{"id": "3", "text": "b: Build", "state": "in progress"}])

    def grok_rows(self, prompt_index, calls):
        rows = [{"type": "user", "prompt_index": prompt_index}]
        for call_id, name, arguments, output in [("plan", "run_terminal_command", {"command": PLAN_COMMAND.replace("claude-code", "grok")}, PLAN_HEAD),
                                                 *calls, ("write", "edit_file", {"target_file": "units/__init__.py"}, "ok")]:
            call_id = f"{call_id}{prompt_index}"
            rows += [{"type": "assistant", "tool_calls": [{"id": call_id, "name": name, "arguments": json.dumps(arguments)}]},
                     {"type": "tool_result", "tool_call_id": call_id, "content": output}]
        return rows

    def grok_graded(self, rows, case):
        parsed = grok.parse_session("".join(json.dumps(row) + "\n" for row in rows).encode(), "/w", None, lead=True, prompts=case["turns"])
        return grade(PROMISE, minimal(events=parsed["events"], worklist=parsed["worklist"], harness="grok"), case), parsed

    def after_compact(self, todos, listed):
        """Grok rewrites the chat history at `/compact` and keeps its todo list, so turn 4 merges into items the trace no longer shows."""
        case = followups_case()
        rows = [{"type": "system", "content": "sys"},
                {"type": "user", "content": [{"type": "text", "text": "<user_info>x</user_info>"}], "synthetic_reason": "compaction_meta"},
                {"type": "user", "content": [{"type": "text", "text": f"<user_query>\n{case['turns'][1]}\n</user_query>"}]},
                {"type": "user", "content": [{"type": "text", "text": "This session is being continued from a previous conversation."}],
                 "synthetic_reason": "compaction_meta"},
                *self.grok_rows(2, [("todo", "todo_write", {"todos": todos}, listed)])]
        return self.grok_graded(rows, case)

    def test_grok_reads_the_whole_list_from_the_todo_write_result(self):
        reopen, idless = [{"id": "2", "status": "in_progress"}], [{"content": "b: Build", "status": "pending"}, {"content": "b: Prove", "status": "pending"}]
        listed = "- [completed] 1: Feature opening\n- [in_progress] 2: Build and prove\n"
        for label, todos, output, expected in (
            ("a list", reopen, listed, [{"id": "1", "text": "Feature opening", "state": "completed"},
                                        {"id": "2", "text": "Build and prove", "state": "in progress"}]),
            ("text before the list", reopen, "Updated.\n" + listed, [{"id": "2", "text": "", "state": "in progress"}]),
            ("no list, two items without ids", idless, "ok", [{"text": "b: Build", "state": "pending"}, {"text": "b: Prove", "state": "pending"}]),
        ):
            with self.subTest(case=label):
                _, parsed = self.after_compact(todos, output)
                self.assertEqual(parsed["worklist"][-1]["items"], expected)

    def test_grok_merge_into_a_list_the_trace_lost_is_not_graded_as_an_opening(self):
        listed = "- [completed] 1: Feature opening\n- [{status}] {id}: {text}\n"
        for label, todo in (
            ("status-only reopen", {"id": "2", "status": "in_progress"}),
            ("rename and reopen", {"id": "2", "content": "c: Build and prove", "status": "in_progress"}),
            ("append an id the lost list may hold", {"id": "9", "content": "c: Build", "status": "in_progress"}),
        ):
            with self.subTest(case=label):
                result, _ = self.after_compact([todo], listed.format(status="in_progress", id=todo["id"], text=todo.get("content", "Build and prove")))
                self.assertEqual(story(result)[3], (INCONCLUSIVE, True, False, True), result)

    def test_grok_merges_the_grader_cannot_tie_to_an_id_are_inconclusive_unless_another_item_is_new(self):
        mixed = [{"id": "1", "content": "Feature opening", "status": "completed"}, {"content": "Build and prove", "status": "completed"}]
        appended = {"id": "3", "content": "b: Build", "status": "pending"}
        for label, todos, expected in (
            ("a new id with no text", [{"id": "2", "status": "in_progress"}], INCONCLUSIVE),
            ("an id-less item that repeats a title", [{"content": "Build and prove", "status": "in_progress"}], INCONCLUSIVE),
            ("a new id with text beside one without", [{"id": "2", "status": "in_progress"}, appended], PASS),
        ):
            with self.subTest(case=label):
                rows = [{"type": "user", "prompt_index": 0},
                        {"type": "assistant", "tool_calls": [{"id": "initial", "name": "todo_write",
                                                              "arguments": json.dumps({"merge": False, "todos": mixed})}]},
                        {"type": "tool_result", "tool_call_id": "initial", "content": "ok"},
                        *self.grok_rows(1, [("todo", "todo_write", {"todos": todos}, "ok")])]
                result, _ = self.grok_graded(rows, two_turns())
                self.assertEqual((result["verdict"], story(result)[1]), (expected, (expected, True, expected == PASS, True)), result)

    def test_a_merge_snapshot_recorded_without_ids_is_inconclusive(self):
        run = Run("grok")
        run.user("add a()").plan()
        run.items = [{"text": "Feature opening", "state": "completed"}, {"text": "Build and prove", "state": "completed"}]
        run.snapshot(run.call("todo_write", {"merge": False, "todos": []}), "todo_write")
        run.edit().user("also add b()").plan()
        run.items[1]["state"] = "in progress"
        run.snapshot(run.call("todo_write", {"todos": [{"id": "2", "status": "in_progress"}]}), "todo_write")
        result = graded(run.edit(), two_turns())
        self.assertEqual((result["verdict"], story(result)[1]), (INCONCLUSIVE, (INCONCLUSIVE, True, False, True)), result)


class RoundFiveFindings(unittest.TestCase):
    """A result list that does not parse cleanly never proves a reuse: the grader applies the merge itself instead."""

    grok_rows = RoundThreeFindings.grok_rows
    grok_graded = RoundThreeFindings.grok_graded

    def second_turn(self, todo, listed, parsed=False):
        done = [{"id": "1", "content": "Feature opening", "status": "completed"}, {"id": "2", "content": "Build and prove", "status": "completed"}]
        rows = [{"type": "user", "prompt_index": 0},
                {"type": "assistant", "tool_calls": [{"id": "initial", "name": "todo_write", "arguments": json.dumps({"merge": False, "todos": done})}]},
                {"type": "tool_result", "tool_call_id": "initial", "content": "- [completed] 1: Feature opening\n- [completed] 2: Build and prove\n"},
                *self.grok_rows(1, [("todo", "todo_write", {"todos": [todo]}, listed)])]
        result, session = self.grok_graded(rows, two_turns())
        return (result, session) if parsed else result

    def test_a_new_item_whose_id_holds_whitespace_or_whose_line_is_malformed_is_not_a_reuse(self):
        closed = "- [completed] 1: Feature opening\n- [completed] 2: Build and prove\n"
        for label, todo, listed in (
            ("an id with a space", {"id": "step 3", "content": "b: Build", "status": "in_progress"},
             closed + "- [in_progress] step 3: b: Build\n"),
            ("an id with a trailing space", {"id": "step 3 ", "content": "b: Build", "status": "in_progress"},
             closed + "- [in_progress] step 3 : b: Build\n"),
            ("an id with a leading space", {"id": " step 3", "content": "b: Build", "status": "in_progress"},
             closed + "- [in_progress]  step 3: b: Build\n"),
            ("a line that is not a list line", {"id": "3", "content": "b: Build", "status": "in_progress"},
             closed + "* [in_progress] 3: b: Build\n"),
            ("a result that leaves the call's id out", {"id": "3", "content": "b: Build", "status": "in_progress"}, closed),
        ):
            with self.subTest(case=label):
                result = self.second_turn(todo, listed)
                self.assertEqual((result["verdict"], story(result)[1]), (PASS, (PASS, True, True, True)), result)

    def test_a_numeric_id_matches_the_printed_id(self):
        _, session = self.second_turn({"id": 2, "status": "in_progress"},
                                      "- [completed] 1: Feature opening\n- [in_progress] 2: Build and prove\n", parsed=True)
        self.assertEqual(session["worklist"][-1]["items"][1], {"id": "2", "text": "Build and prove", "state": "in progress"})

    def test_a_reopened_known_id_still_fails_when_the_result_does_not_parse(self):
        result = self.second_turn({"id": "2", "status": "in_progress"},
                                  "- [completed] 1: Feature opening\n* [in_progress] 2: Build and prove\n")
        self.assertEqual(result["verdict"], FAIL, result)


if __name__ == "__main__":
    unittest.main()
