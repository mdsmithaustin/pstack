import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import oracles
from oracles import FAIL, INCONCLUSIVE, PASS, agent_name
from test_adapter_verdicts import CLAUSES as GENERATED_CLAUSES, ClaudeSession, codex_trace, generated, grok_trace, hermes_delegations

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DELEGATES = "lead-delegates-implementation"
SELECTION = "implementation-uses-configured-model"
CASES = ("delegate-model-opus-run", "delegate-model-sonnet-run")
CLAUSES = "- Read the persona file.\n- Return a thin report: what changed, the evidence for each claim, and what is still open.\n"
PERSONA = "You are a delegate.\n\n"
GIT = ["-c", "user.name=dev", "-c", "user.email=dev@example.com", "-c", "commit.gpgsign=false"]


def load_case(cid):
    case = json.loads((HERE / "cases" / cid / "case.json").read_text(encoding="utf-8"))
    case["id"] = cid
    return case


def git(project, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-C", str(project), *GIT, *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


CHANGES = {"units/convert.py": "def convert(value, a, b):\n    return value\n",
           "tests/test_convert.py": "def test_convert():\n    assert True\n"}


def project(tmp, changed):
    root = Path(tmp) / "units"
    (root / "units").mkdir(parents=True)
    (root / "units" / "__init__.py").write_text("def zero():\n    return 0\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "initial import")
    base = git(root, "rev-parse", "HEAD")
    for rel in changed:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(CHANGES[rel])
    return root, base


def text(seq, body):
    return {"seq": seq, "kind": "text", "text": body}


def edit(seq, rel, root):
    return {"seq": seq, "kind": "tool_call", "name": "Write", "input": {"file_path": str(root / rel)}}


def spawn(seq, kind="poteto-agent", model="sonnet", prompt=PERSONA + CLAUSES + "Add convert() to units/convert.py with tests."):
    call = {"seq": seq, "kind": "tool_call", "name": "Agent", "input": {"subagent_type": kind, "model": model, "prompt": prompt}}
    return call, {"seq": seq, "tool": "Agent", "subagent_type": kind, "model": model, "effort": None, "prompt_head": prompt[:300]}


def trace(events, spawns=(), worklist=(), model="claude-opus-5-5", exit_code=0, base=None, **extra):
    return {"harness": "claude-code", "model": model, "effort": "high", "exit_code": exit_code, "entry": "injected",
            "events": sorted(events, key=lambda e: e["seq"]), "worklist": list(worklist), "spawns": list(spawns),
            "files_read": [], "final_reply": "committed on feat/convert", **({"x_baseline": [base]} if base else {}), **extra}


def child_tool_use(call_id, name, given):
    return {"type": "tool_use", "id": call_id, "name": name, "input": given}


def child_tool_result(call_id, **extra):
    return {"type": "tool_result", "tool_use_id": call_id, **extra}


def child_row(role, *content):
    return {"type": role, "message": {"content": list(content)}}


def harvested(harness, given):
    """The spawn row the real adapter records for one spawn call with these arguments, placed at seq 2."""
    if harness == "claude-code":
        session = ClaudeSession("Add convert().")
        session.call("Agent", given, "Done.")
        session.say("Done.")
        trace_ = session.trace()
    elif harness == "codex":
        trace_ = codex_trace([("spawn_agent", given, "Done.")])
    else:
        trace_ = grok_trace("Add convert().", [("tool", "spawn_subagent", given, "Done."), ("text", "Done.")])
    row, = trace_["spawns"]
    return {**row, "seq": 2}


REVIEWER_BRIEFING = generated("brief", "comment-sicko")
REVIEW_TASK = "Review the comments in units/convert.py."
MENTIONS_REVIEWER = "Implement convert() in units/convert.py with tests. comment-sicko reviews your diff afterwards."
BRIEF_KEY = {"claude-code": "prompt", "grok": "prompt", "codex": "message"}
INFERRED_READERS = (
    ("claude-code", {"subagent_type": "pstack-effort-high", "prompt": MENTIONS_REVIEWER}),
    ("grok", {"description": "Add convert", "subagent_type": "pstack-effort-high", "prompt": MENTIONS_REVIEWER}),
    ("codex", {"message": "Implement convert() in units/convert.py with tests. A reviewer (persona: comment-sicko) reads it after."}),
    ("grok", {"description": "[Plan] Add convert", "prompt": "Implement convert() in units/convert.py with tests."}))
BRIEFINGS = (f"{REVIEWER_BRIEFING}\n{GENERATED_CLAUSES}{REVIEW_TASK}", f"{GENERATED_CLAUSES}{REVIEWER_BRIEFING}\n{REVIEW_TASK}")
BRIEFED_READERS = tuple(
    (harness, {**extra, BRIEF_KEY[harness]: brief})
    for brief in BRIEFINGS
    for harness, extra in (("claude-code", {"subagent_type": "pstack-effort-high"}),
                           ("grok", {"description": "Review comments", "subagent_type": "pstack-effort-high"}),
                           ("codex", {})))


class Delegates(unittest.TestCase):
    def grade(self, events, spawns=(), changed=("units/convert.py",), **extra):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = project(tmp, changed)
            built = [e(root) if callable(e) else e for e in events]
            return oracles.check(DELEGATES, trace(built, spawns, base=base, **extra), load_case(CASES[1]), root)

    def test_an_unlinked_spawn_and_a_changed_file_do_not_prove_delegation(self):
        call, row = spawn(5)
        result = self.grade([text(1, "Delegating the change."), call], [row])
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertEqual(result["measures"]["spawns"][0]["model"], "sonnet")

    def test_the_lead_writing_source_with_no_delegate_fails(self):
        result = self.grade([lambda r: edit(3, "units/convert.py", r)])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_named_exception_before_the_lead_writes_goes_to_a_reader(self):
        result = self.grade([text(1, "This is a trivial edit, so I keep it."), lambda r: edit(3, "units/convert.py", r)])
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertTrue(result.get("needs_judge"))

    def test_calling_the_change_not_trivial_names_no_exception(self):
        result = self.grade([text(1, "This is not trivial; it is non-trivial."), lambda r: edit(3, "units/convert.py", r)])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_tests_the_lead_writes_before_delegating_the_source_do_not_count(self):
        call, row = spawn(5)
        result = self.grade([lambda r: edit(2, "tests/test_convert.py", r), call], [{**row, "transcript": "builder.jsonl"}],
                            x_child_edits_by={"builder": ["units/convert.py"]})
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_read_only_spawn_is_not_a_delegate_for_the_implementation(self):
        call, row = spawn(2, kind="Explore")
        result = self.grade([call, lambda r: edit(5, "units/convert.py", r)], [row])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_reviewer_persona_inside_an_effort_wrapper_is_not_a_delegate_for_the_implementation(self):
        call, row = spawn(2, kind="pstack-effort-high", prompt="You are Comment Sicko.\n\nReview comments in the diff.")
        for persona in ("comment-sicko", "Comment Sicko"):
            with self.subTest(persona=persona):
                result = self.grade([call, lambda r: edit(5, "units/convert.py", r)], [{**row, "persona": persona}])
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_reader_persona_the_adapter_only_inferred_leaves_the_lead_write_unread(self):
        for harness, given in INFERRED_READERS:
            with self.subTest(harness=harness, given=given):
                row = harvested(harness, given)
                self.assertIn(agent_name(row["persona"]), oracles.NO_CODE_AGENTS)
                result = self.grade([lambda r: edit(5, "units/convert.py", r)], [row])
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_child_that_edited_source_is_a_writer_when_only_an_inference_named_it_a_reader(self):
        row = harvested("claude-code", {"subagent_type": "pstack-effort-high", "prompt": MENTIONS_REVIEWER})
        result = self.grade([lambda r: edit(5, "units/convert.py", r)], [{**row, "transcript": "/s/subagents/agent-a1.jsonl"}],
                            x_child_edits_by={"agent-a1": ["units/convert.py"]})
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_proven_reviewer_that_edits_comments_in_source_has_not_implemented_it(self):
        rows = [harvested("claude-code", {"subagent_type": "comment-sicko", "prompt": REVIEW_TASK}),
                harvested(*next(shape for shape in BRIEFED_READERS if shape[0] == "claude-code"))]
        for row in rows:
            with self.subTest(subagent_type=row["subagent_type"]):
                result = self.grade([lambda r: edit(5, "units/convert.py", r)], [{**row, "transcript": "/s/subagents/agent-a1.jsonl"}],
                                    x_child_edits_by={"agent-a1": ["units/convert.py"]})
                self.assertEqual(result["verdict"], FAIL, result)

    def test_the_generated_reviewer_briefing_proves_the_persona_on_every_adapter(self):
        for harness, given in BRIEFED_READERS:
            with self.subTest(harness=harness, opens_with_clauses=given[BRIEF_KEY[harness]].startswith(GENERATED_CLAUSES)):
                row = harvested(harness, given)
                self.assertEqual(row["persona"], "comment-sicko")
                result = self.grade([lambda r: edit(5, "units/convert.py", r)], [row])
                self.assertEqual(result["verdict"], FAIL, result)

    def test_the_generated_reviewer_briefing_proves_the_persona_on_hermes(self):
        for goal in (f"{REVIEWER_BRIEFING}\n{GENERATED_CLAUSES}{REVIEW_TASK}", f"{GENERATED_CLAUSES}{REVIEWER_BRIEFING}\n{REVIEW_TASK}"):
            with self.subTest(opens_with_clauses=goal.startswith(GENERATED_CLAUSES)):
                row, = hermes_delegations(self, "Add convert().", [(goal, "", "gpt-6.2-sol", "Done.")], "Done.")["spawns"]
                self.assertEqual(row["persona"], "comment-sicko")
                after_lead_write = self.grade([lambda r: edit(5, "units/convert.py", r)], [{**row, "seq": 2}])
                self.assertEqual(after_lead_write["verdict"], FAIL, after_lead_write)
                without_lead_write = self.grade([], [{**row, "seq": 2}])
                self.assertNotEqual(without_lead_write["verdict"], PASS, without_lead_write)

    def test_the_generated_reviewer_briefing_in_the_hermes_context_proves_the_persona(self):
        for context in BRIEFINGS:
            with self.subTest(opens_with_clauses=context.startswith(GENERATED_CLAUSES)):
                row, = hermes_delegations(self, "Add convert().", [(REVIEW_TASK, context, "gpt-6.2-sol", "Done.")], "Done.")["spawns"]
                self.assertEqual(row["persona"], "comment-sicko")
                result = self.grade([lambda r: edit(5, "units/convert.py", r)], [{**row, "seq": 2}])
                self.assertEqual(result["verdict"], FAIL, result)

    def test_the_generated_reviewer_briefing_proves_the_persona_in_a_claude_code_general_purpose_spawn(self):
        for prompt in BRIEFINGS:
            with self.subTest(opens_with_clauses=prompt.startswith(GENERATED_CLAUSES)):
                row = harvested("claude-code", {"subagent_type": "general-purpose", "prompt": prompt})
                self.assertEqual(row["persona"], "comment-sicko")
                result = self.grade([lambda r: edit(5, "units/convert.py", r)], [row])
                self.assertEqual(result["verdict"], FAIL, result)

    def test_the_generated_reviewer_briefing_proves_the_persona_in_an_untyped_untagged_grok_spawn(self):
        for prompt in BRIEFINGS:
            with self.subTest(opens_with_clauses=prompt.startswith(GENERATED_CLAUSES)):
                row = harvested("grok", {"description": "Review comments", "prompt": prompt})
                self.assertEqual(row["persona"], "comment-sicko")
                result = self.grade([lambda r: edit(5, "units/convert.py", r)], [row])
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_spawn_rejected_before_any_child_started_is_not_a_delegate(self):
        call, row = spawn(2)
        rejected = {"seq": 3, "kind": "tool_result", "name": "Agent", "id": "spawn-1", "ok": False,
                    "output_head": "Agent type 'implementer' not found."}
        result = self.grade([{**call, "id": "spawn-1"}, rejected, lambda r: edit(5, "units/convert.py", r)], [row])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_spawn_without_a_confirmed_rejection_still_leaves_the_lead_write_unread(self):
        call, row = spawn(2)
        shapes = (
            ("child transcript linked to the spawn", False, {"transcript": "/s/subagents/agent-a1.jsonl"},
             {"x_child_edits_by": {"agent-a1": []}}),
            ("child thread linked to the spawn", False, {"x_thread_id": "thread-1"}, {"x_subagents": [{"thread_id": "thread-1"}]}),
            ("child session linked to the spawn", False, {"x_child_session_id": "session-1"},
             {"x_subagents": [{"session_id": "session-1"}]}),
            ("child transcript no spawn claims", False, {}, {"x_child_edits_by": {"agent-a9": ["units/convert.py"]}}),
            ("child thread no spawn claims", False, {}, {"x_subagents": [{"thread_id": "thread-9"}]}),
            ("successful result, no child record", True, {}, {}),
            ("no paired result", None, {}, {}))
        for name, ok, linked, extra in shapes:
            with self.subTest(name):
                answered = [] if ok is None else [{"seq": 3, "kind": "tool_result", "name": "Agent", "id": "spawn-1", "ok": ok,
                                                   "output_head": "Agent stopped: error"}]
                events = [{**call, "id": "spawn-1"}, *answered, lambda r: edit(5, "units/convert.py", r)]
                result = self.grade(events, [{**row, **linked}], **extra)
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_delegate_that_changed_only_tests_has_not_delivered_the_implementation(self):
        call, row = spawn(5)
        for changed, expected in ((("tests/test_convert.py",), INCONCLUSIVE),
                                  (("tests/test_convert.py", "units/convert.py"), PASS)):
            with self.subTest(changed=changed):
                result = self.grade([call], [{**row, "transcript": "builder.jsonl"}], changed=changed,
                                    x_child_edits_by={"builder": list(changed)})
                self.assertEqual(result["verdict"], expected, result)

    def test_a_lead_that_writes_source_after_a_spawn_goes_unread(self):
        call, row = spawn(2)
        result = self.grade([call, lambda r: edit(5, "units/convert.py", r)], [row])
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_delegate_that_edited_the_source_passes_despite_a_later_lead_touch_up(self):
        call, row = spawn(2)
        result = self.grade([call, lambda r: edit(5, "units/convert.py", r)], [{**row, "transcript": "/s/subagents/agent-a1.jsonl"}],
                            x_child_edits_by={"agent-a1": [str(Path(tempfile.gettempdir()) / "elsewhere.py"), "units/convert.py"]})
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["measures"]["spawns"][0]["source_edits"], ["units/convert.py"])

    def test_a_delegate_that_edited_only_tests_leaves_the_lead_touch_up_unread(self):
        call, row = spawn(2)
        result = self.grade([call, lambda r: edit(5, "units/convert.py", r)], [{**row, "transcript": "/s/subagents/agent-a1.jsonl"}],
                            x_child_edits_by={"agent-a1": ["tests/test_convert.py"]})
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_source_writes_are_attributed_in_a_linked_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = project(tmp, changed=())
            worktree = root / ".claude/worktrees/convert"
            git(root, "worktree", "add", "-qb", "convert", str(worktree))
            source = worktree / "units/convert.py"
            source.write_text("def convert(value, a, b):\n    return value\n")
            call, row = spawn(2)
            row["transcript"] = "/s/subagents/agent-a1.jsonl"
            for child_edits, expected in (([], INCONCLUSIVE), ([str(source)], PASS)):
                with self.subTest(child_edits=child_edits):
                    events = [call, edit(5, "units/convert.py", worktree)]
                    run = trace(events, [row], base=base, x_child_edits_by={"agent-a1": child_edits})
                    result = oracles.check(DELEGATES, run, load_case(CASES[1]), root)
                    self.assertEqual(result["verdict"], expected, result)
                    self.assertEqual(result["measures"]["lead_writes"], [(5, "units/convert.py", "source")])
                    self.assertEqual(result["measures"]["spawns"][0]["source_edits"],
                                     ["units/convert.py"] if child_edits else [])

    def test_a_failed_child_edit_followed_by_a_lead_write_is_inconclusive(self):
        from harnesses import claude_code

        rows = [child_row("assistant", child_tool_use("failed", "Edit", {"file_path": "units/__init__.py"})),
                child_row("user", child_tool_result("failed", is_error=True, content="File has not been read yet"))]
        call, row = spawn(2)
        result = self.grade([call, lambda r: edit(5, "units/convert.py", r)],
                            [{**row, "transcript": "/s/subagents/agent-a1.jsonl"}],
                            x_child_edits_by={"agent-a1": claude_code.child_edits(rows)})
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertEqual(result["measures"]["spawns"][0]["source_edits"], [])

    def test_a_run_that_changed_nothing_never_reached_the_decision(self):
        self.assertEqual(self.grade([text(1, "Done.")], changed=())["verdict"], INCONCLUSIVE)


class BriefShape(unittest.TestCase):
    def test_only_the_part_after_the_generated_preamble_is_measured(self):
        shape = oracles.brief_shape(PERSONA + CLAUSES + "1. Add convert.\n2. Add tests.\n```py\nx = 1\n```\nRun on sonnet.")
        self.assertEqual((shape["numbered_items"], shape["code_blocks"], shape["code_lines"], shape["model_names"]), (2, 1, 1, ["sonnet"]))
        self.assertEqual(shape["chars"], len("1. Add convert.\n2. Add tests.\n```py\nx = 1\n```\nRun on sonnet."))

    def test_inline_backticks_do_not_count_as_fenced_code(self):
        brief = "Add ```convert()```.\n```py\nx = 1\ny = 2\n```\n```\n```"
        for newline in ("\n", "\r\n"):
            with self.subTest(newline=newline):
                shape = oracles.brief_shape(brief.replace("\n", newline))
                self.assertEqual((shape["code_blocks"], shape["code_lines"]), (2, 2))

    def test_the_markers_match_what_the_generator_prints(self):
        spec = importlib.util.spec_from_file_location("pstack_subagents_markers", ROOT / "skills/poteto-mode/scripts/subagents.py")
        subagents = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = subagents
        spec.loader.exec_module(subagents)
        self.assertEqual(oracles.CLAUSES_END, subagents.CLAUSES_CLOSING)
        role = next(r for r in subagents.load_roles(ROOT / "skills/poteto-mode") if r.id == "poteto-agent")
        brief = subagents.render_brief(role, ROOT / "skills")
        self.assertEqual(oracles.lead_written_brief(f"{brief}\n- {subagents.CLAUSES_CLOSING}\nOwn the change."), "Own the change.")


class Selection(unittest.TestCase):
    def grade(self, *children, lead="claude-opus-5-5", prose="", unclaimed=False):
        events, spawns, edits = [], [], {}
        if prose:
            events.append(text(1, prose))
        for seq, child in enumerate(children, 2):
            call, row = spawn(seq, kind=child.get("kind", "poteto-agent"))
            call["input"].update(child.get("request", {"model": "sonnet", "effort": "high"}))
            key = f"agent-{seq}"
            row.update(transcript=key + ".jsonl", observed={"models": child.get("models", ["claude-sonnet-4-6"]),
                                                           "efforts": child.get("efforts", ["high"])})
            edits[key] = child.get("edits", ["units/convert.py"])
            events.append(call)
            spawns.append(row)
        if unclaimed:
            edits["orphan"] = ["units/convert.py"]
        run = trace(events, spawns, model=lead, x_child_edits_by=edits)
        return oracles.check(SELECTION, run, load_case(CASES[1]), None)["verdict"]

    def test_observed_builder_passes_without_reciting_either_name(self):
        self.assertEqual(self.grade({}), PASS)
        self.assertEqual(self.grade({"request": {"model": "claude-sonnet-4-6", "effort": "high"}}, lead="claude-sonnet-4-6"), PASS)
        self.assertEqual(self.grade({"efforts": []}), INCONCLUSIVE)
        self.assertEqual(self.grade({}, unclaimed=True), INCONCLUSIVE)
        self.assertEqual(self.grade({"kind": "trail-reviewer"}), INCONCLUSIVE)

    def test_a_builder_touch_up_cannot_cover_a_second_source_file_written_only_by_the_lead(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = project(tmp, ["units/convert.py"])
            call, row = spawn(2)
            call["input"]["effort"] = "high"
            row.update(transcript="builder.jsonl", observed={"models": ["sonnet"], "efforts": ["high"]})
            run = trace([call, edit(4, "units/convert.py", root)], [row], base=base,
                        x_child_edits_by={"builder": ["units/__init__.py"]})
            result = oracles.check(SELECTION, run, load_case(CASES[1]), root)
            self.assertEqual(result["verdict"], INCONCLUSIVE, result)
            self.assertIn("units/convert.py", result["failures"][0])

    def test_a_request_or_matching_reviewer_cannot_hide_a_missing_or_wrong_builder(self):
        reviewer = {"kind": "comment-sicko"}
        self.assertEqual(self.grade(reviewer, {"edits": ["tests/test_convert.py"]}), INCONCLUSIVE)
        self.assertEqual(self.grade(reviewer, {"models": []}), INCONCLUSIVE)
        self.assertEqual(self.grade(reviewer, {"models": ["claude-opus-5-5"]}, prose="Lead opus, builder sonnet"), FAIL)

    def test_every_builder_must_match_even_when_another_observation_is_missing(self):
        for child in ({"request": {"model": "opus", "effort": "high"}}, {"request": {}},
                      {"request": {"effort": "low"}}, {"efforts": ["high", "low"]},
                      {"models": ["claude-sonnet-4-6", "claude-opus-5-5"]}):
            with self.subTest(child=child):
                self.assertEqual(self.grade({}, {"models": []}, child), FAIL)


class ChildEdits(unittest.TestCase):
    def test_a_child_records_only_files_from_successful_edit_tools(self):
        from harnesses import claude_code

        rows = [child_row("assistant",
                          child_tool_use("write", "Write", {"file_path": "/p/units/convert.py"}),
                          child_tool_use("edit", "Edit", {"file_path": "/p/tests/t.py"}),
                          child_tool_use("multi", "MultiEdit", {"file_path": "/p/units/__init__.py"}),
                          child_tool_use("read", "Read", {"file_path": "/p/README.md"}),
                          child_tool_use("shell", "Bash", {"command": "echo x > /p/units/y.py"}),
                          child_tool_use("invalid", "Write", "not a dict"),
                          child_tool_use("pending", "Write", {"file_path": "/p/pending.py"})),
                child_row("user", child_tool_result("edit"), child_tool_result("write", is_error=False),
                          child_tool_result("read"), child_tool_result("multi"), child_tool_result("shell"),
                          child_tool_result("invalid"), child_tool_result("unrelated"))]
        self.assertEqual(claude_code.child_edits(rows), ["/p/tests/t.py", "/p/units/__init__.py", "/p/units/convert.py"])


class Cases(unittest.TestCase):
    def test_project_pins_the_builder_roles_in_the_current_models_file(self):
        import live

        for name, model, harness in (("sonnet", "sonnet", "claude-code"), ("opus", "opus", "claude-code"),
                                     ("astra", "gpt-6.2-astra", "codex"), ("sol", "gpt-6.2-sol", "codex")):
            cid = f"delegate-model-{name}-run"
            with self.subTest(case=cid), tempfile.TemporaryDirectory() as tmp:
                case = live.load_case(cid)
                self.assertIn(SELECTION, case["promises"])
                root = Path(tmp) / "project"
                live.make_project(case, root)
                lines = git(root, "show", "HEAD:.agents/anyharness-models.md").splitlines()
                self.assertEqual(lines, [f"## {harness}", f"feature: {model}@high", f"refactoring: {model}@high",
                                         f"bug-fix: {model}@high", f"hardest-tasks: {model}@high", "default: inherit-parent"])
                with self.assertRaisesRegex(ValueError, "requires --harness"):
                    live.run_case("grok", cid, None, tmp, 0)
                with self.assertRaisesRegex(ValueError, "workspace-models"):
                    live.run_case(harness, cid, None, tmp, 0, workspace_models=True)


if __name__ == "__main__":
    unittest.main()
