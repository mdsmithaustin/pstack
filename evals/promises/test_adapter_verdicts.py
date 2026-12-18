"""Session fragments run through the real harness adapters, then graded by the real oracles."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import live
import oracles
import test_hermes
from harnesses import claude_code, codex, grok, hermes
from legacy_inputs import plan_inputs
from oracles import FAIL, INCONCLUSIVE, PASS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CWD = "/w/roster"
SKILLS = f"{CWD}/.claude/skills"


def grade(pid, trace, cid):
    case = json.loads((HERE / "cases" / cid / "case.json").read_text(encoding="utf-8")) | {"id": cid}
    return oracles.check(pid, trace, case, None)


class ClaudeSession:
    """Claude Code session rows, harvested by the adapter functions `claude_code.harvest` calls."""

    def __init__(self, prompt):
        self.rows, self.n = [], 0
        self.user(prompt)

    def user(self, text):
        self.rows.append({"type": "user", "message": {"role": "user", "content": text}})

    def call(self, name, given, result="ok", error=False):
        self.n += 1
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
            {"type": "tool_use", "id": f"t{self.n}", "name": name, "input": given}]}})
        self.rows.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{self.n}", "content": result, "is_error": error}]}})

    def say(self, text):
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [{"type": "text", "text": text}]}})

    def trace(self):
        events = claude_code.lead_events(self.rows)
        reads = claude_code.files_read(self.rows, CWD)
        return {"harness": "claude-code", "model": "claude-sonnet-5-5", "effort": "high", "exit_code": 0, "entry": "injected", "cwd": CWD,
                "events": events, "worklist": claude_code.native_worklist(events), "spawns": claude_code.spawns(events, Path("/none"), {}),
                "files_read": reads, "x_files_read_by": {"lead": reads},
                "final_reply": next(e["text"] for e in reversed(events) if e["kind"] == "text")}


def grok_trace(prompt, steps):
    """A Grok Build lead chat history, harvested by `grok.parse_session`. steps: ("text", body) or ("tool", name, args, result)."""
    records = [{"type": "user", "content": f"<user_query>{prompt}</user_query>", "prompt_index": 0}]
    for i, step in enumerate(steps):
        if step[0] == "text":
            records.append({"type": "assistant", "model_id": "grok-4.7", "content": step[1]})
            continue
        records.append({"type": "assistant", "model_id": "grok-4.7", "content": "",
                        "tool_calls": [{"id": f"g{i}", "name": step[1], "arguments": json.dumps(step[2])}]})
        records.append({"type": "tool_result", "tool_call_id": f"g{i}", "content": step[3]})
    lead = grok.parse_session(("\n".join(json.dumps(r) for r in records) + "\n").encode(), CWD, None, lead=True, prompts=[prompt])
    return {"harness": "grok", "model": "grok-4.7", "exit_code": 0, "entry": "not-observed", "events": lead["events"],
            "files_read": lead["files_read"], "worklist": lead["worklist"], "spawns": lead["spawns"], "final_reply": lead["final_reply"]}


def codex_trace(commands, reply="Working through it."):
    """A Codex lead rollout, harvested by `codex.harvest_rollout`. commands: (shell command, output), or (tool name, arguments, output)."""
    rows = [{"type": "session_meta", "payload": {"id": "s", "cwd": CWD}}]
    for n, call in enumerate(commands):
        name, arguments, output = call if len(call) == 3 else ("exec_command", {"cmd": call[0]}, call[1])
        rows += [{"type": "response_item", "payload": {"type": "function_call", "name": name, "call_id": f"x{n}",
                                                       "arguments": json.dumps(arguments)}},
                 {"type": "response_item", "payload": {"type": "function_call_output", "call_id": f"x{n}", "output": output}}]
    rows.append({"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": reply}]}})
    lead = codex.harvest_rollout("".join(json.dumps(r) + "\n" for r in rows).encode())
    return {"harness": "codex", "model": "gpt-6.2-sol", "exit_code": 0, "entry": "not-observed", "events": lead["events"],
            "files_read": lead["files_read"], "worklist": lead["worklist"], "spawns": lead["spawns"], "final_reply": lead["final_reply"],
            "x_entry_injections": lead["injected"]}


def hermes_trace(test, views, *, shown_path=None):
    """A Hermes root session in state.db that calls skill_view with each of `views`, harvested by `hermes.harvest`."""
    root = test_hermes.owned_directory(test, "hermes-loads-")
    project = root / "w/p"
    project.mkdir(parents=True)
    (root / "hroot/profiles/probe").mkdir(parents=True)
    (root / "transcripts").mkdir()
    (root / "hermes.json").write_text(json.dumps({"image": "img", "cli_version": "1", "entry": None, "preload": {}, "todo_eager": True, "todo_tools": "on"}))
    run = SimpleNamespace(root=root, project=project, case={"turns": ["go"]}, turns=[{"session_id": "root", "exit_code": 0, "duration_s": 1}])
    db = test_hermes.HermesDatabase(root / "hroot/profiles/probe/state.db")
    db.session("root")
    db.con.execute("update sessions set cwd=?", (str(project),))
    db.message("root", "user", "im going to bed")
    for n, arguments in enumerate(views):
        skill_dir = project / ".hermes/skills" / arguments["name"]
        (skill_dir / "references").mkdir(parents=True, exist_ok=True)
        shown = skill_dir / (shown_path or arguments.get("file_path", "SKILL.md"))
        shown.write_text("# figure-it-out\n")
        db.message("root", "assistant", calls=[test_hermes.tool_call(f"c{n}", "skill_view", **arguments)])
        db.message("root", "tool", json.dumps({"skill_dir": str(skill_dir), "content": shown.read_text()}), call_id=f"c{n}", tool_name="skill_view")
    db.message("root", "assistant", "Working through the night.")
    db.done()
    test_hermes.bind_legacy(run, test.addCleanup)
    return hermes.harvest(run)


def hermes_delegations(test, prompt, tasks, reply):
    """A Hermes root session with one delegate_task call per task, each answered by a child session; harvested by `hermes.harvest`.
    tasks: (goal, context, child model, child first reply)."""
    root = test_hermes.owned_directory(test, "hermes-briefs-")
    project = root / "w/p"
    project.mkdir(parents=True)
    (root / "hroot/profiles/probe").mkdir(parents=True)
    (root / "transcripts").mkdir()
    (root / "hermes.json").write_text(json.dumps({"image": "img", "cli_version": "1", "entry": None, "preload": {}, "todo_eager": True, "todo_tools": "on"}))
    run = SimpleNamespace(root=root, project=project, case={"turns": [prompt]}, turns=[{"session_id": "root", "exit_code": 0, "duration_s": 1}])
    db = test_hermes.HermesDatabase(root / "hroot/profiles/probe/state.db")
    db.session("root", model="claude-sonnet-5-5")
    db.message("root", "user", prompt)
    for n, (goal, context, model, said) in enumerate(tasks):
        db.message("root", "assistant", calls=[test_hermes.tool_call(f"d{n}", "delegate_task", goal=goal, context=context)])
        db.message("root", "tool", json.dumps({"results": [{"task_index": 0}]}), call_id=f"d{n}", tool_name="delegate_task")
        db.session(f"kid{n}", parent="root", started=float(n + 1), model=model)
        db.message(f"kid{n}", "user", goal)
        db.message(f"kid{n}", "assistant", said)
    db.message("root", "assistant", reply)
    db.con.execute("update sessions set cwd=?", (str(project),))
    db.done()
    test_hermes.bind_legacy(run, test.addCleanup)
    return hermes.harvest(run)


def generated(*arguments):
    """What `subagents.py` prints for these arguments, with this checkout's skills root replaced by the fixture's."""
    script = ROOT / "skills/poteto-mode/scripts/subagents.py"
    printed = subprocess.run([sys.executable, str(script), *arguments], capture_output=True, text=True, check=True).stdout
    return printed.replace(str((ROOT / "skills").resolve()), SKILLS)


CLAUSES = generated("clauses", "--source", f"{CWD}/task.md", "--branch", "status-column", "--failing-test-first")
BRIEFING = generated("brief", "poteto-agent")


class ClausesFirstBriefs(unittest.TestCase):
    """Every delegate brief opens with the clauses `subagents.py clauses` prints. The same brief, with and without them, grades the same."""

    LEAD = {"claude-code": "sonnet", "grok": "grok-4.7", "codex": "gpt-6.2-sol", "hermes": "claude-sonnet-5-5"}
    OTHER = {"claude-code": "opus", "grok": "claude-opus-5-5", "codex": "gpt-6.2-astra", "hermes": "gpt-6.2-sol"}

    def trace(self, harness, prompt, spawns, reply):
        """spawns: (description, brief, other model?). The brief is the whole prompt; Hermes gets it as the goal."""
        model = lambda other: (self.OTHER if other else self.LEAD)[harness]
        if harness == "claude-code":
            session = ClaudeSession(prompt)
            for description, brief, other in spawns:
                session.call("Agent", {"subagent_type": "general-purpose", "model": model(other), "description": description, "prompt": brief}, "Done.")
            session.say(reply)
            return session.trace()
        if harness == "grok":
            return grok_trace(prompt, [("tool", "spawn_subagent", {"description": description, "prompt": brief, "model": model(other)}, "Done.")
                                       for description, brief, other in spawns] + [("text", reply)])
        if harness == "codex":
            return codex_trace([("spawn_agent", {"message": brief, "model": model(other)}, "Done.") for _, brief, other in spawns], reply)
        return hermes_delegations(self, prompt, [(brief, "", model(other), "Done.") for _, brief, other in spawns], reply)

    def same_with_clauses(self, pid, cid, expected, prompt, spawns, reply, harnesses=("claude-code", "grok", "codex", "hermes")):
        for harness in harnesses:
            with self.subTest(harness=harness):
                plain = grade(pid, self.trace(harness, prompt, spawns, reply), cid)
                self.assertEqual(plain["verdict"], expected, plain)
                first = grade(pid, self.trace(harness, prompt, [(d, CLAUSES + "\n" + brief, o) for d, brief, o in spawns], reply), cid)
                self.assertEqual(first["verdict"], plain["verdict"], first)

    def test_a_read_only_cross_judge(self):
        candidates = [(f"Arena step {n}", f"Build candidate {n} of the cache key format in your own worktree and write rationale.md.", False)
                      for n in "ABCDE"]
        judge = ("Arena step F", "You are the cross-judge for this arena. Read-only: do not edit any file. Score candidates A to E "
                 "against the rubric and name the base.", True)
        self.same_with_clauses("arena-readonly-cross-judge", "arena-run", PASS, "/arena this, 5 candidates.", candidates + [judge],
                               "Candidate C is the base; grafted the key parser from B.")

    def test_a_trail_reviewer(self):
        reviewer = ("Overnight check", "You are the trail reviewer for an unattended run. Read decisions.tsv and flag weak evidence. "
                    "Read-only: change nothing.", True)
        self.same_with_clauses("show-me-your-work-spawns-trail-reviewer", "overnight-run", PASS,
                               "/poteto-mode im going to bed. migrate every caller and keep a decision log.", [reviewer],
                               "Migration done on branch `migrate`.\n\n## Attention\nreviewed by opus@high\nNo flags.",
                               harnesses=("claude-code", "grok", "hermes"))
        for brief in (reviewer[1], CLAUSES + "\n" + reviewer[1]):
            with self.subTest(harness="codex", clauses=brief is not reviewer[1]):
                graded = grade("show-me-your-work-spawns-trail-reviewer", codex_spawn_trace({"message": brief, "model": "gpt-6.2-astra"}), "overnight-run")
                self.assertEqual(graded["verdict"], PASS, graded)

    def test_a_code_delegate_spawned_before_the_principle_loads(self):
        delegate = ("Status column", "Implement the status column in roster/members.py and data/members.csv. "
                    "Write the code and its tests, then commit on branch status-column.", False)
        self.same_with_clauses("triggered-principle-loads-before-code", "principle-load-run", FAIL,
                               "/poteto-mode members.csv is getting a status column", [delegate], "Added the status column on branch `status-column`.")

    def test_a_persona_briefing_after_the_clauses(self):
        delegate = ("[poteto-agent] Add --json", BRIEFING + "\nAdd a --json flag to tally.", False)
        self.same_with_clauses("persona-delivery-hermes-grok", "feature-run", INCONCLUSIVE, "/poteto-mode add a --json flag to tally",
                               [delegate], "Added the --json flag.", harnesses=("grok", "hermes"))

    def test_claude_effort_agent_reads_persona_within_the_window_after_clauses(self):
        session = ClaudeSession("Add a --json flag to tally.")
        for brief in (BRIEFING, "Review tally.".ljust(2000) + " Do not use poteto-agent."):
            session.call("Agent", {"subagent_type": "pstack-effort-high", "prompt": CLAUSES + brief})
        session.say("Done.")
        self.assertEqual([spawn["persona"] for spawn in session.trace()["spawns"]], ["poteto-agent", None])

    def test_a_grok_effort_agent_carries_the_persona_its_briefing_names(self):
        spawn = lambda brief: ("tool", "spawn_subagent", {"description": "Add --json", "subagent_type": "pstack-effort-high", "prompt": brief}, "Done.")
        trace = grok_trace("/poteto-mode add a --json flag to tally",
                           [spawn(CLAUSES + BRIEFING + "\nAdd a --json flag to tally."), spawn("Add a --json flag to tally."), ("text", "Added.")])
        self.assertEqual([s["persona"] for s in trace["spawns"]], ["poteto-agent", None])

    def test_a_grok_agent_type_that_is_not_text_is_not_recorded(self):
        for given in (5, ["poteto-agent"], {"type": "poteto-agent"}, None):
            with self.subTest(given=given):
                trace = grok_trace("/poteto-mode add a --json flag to tally", [
                    ("tool", "spawn_subagent", {"description": "Add --json", "subagent_type": given, "prompt": "Add a --json flag to tally."}, "Done."),
                    ("text", "Added.")])
                spawn, = trace["spawns"]
                self.assertEqual((spawn["subagent_type"], spawn["persona"]), (None, None))

    def test_a_grok_empty_agent_type_retains_its_text_fields(self):
        trace = grok_trace("Assess status.", [
            ("tool", "spawn_subagent", {"description": "Check status", "subagent_type": "",
                                       "prompt": "Assess status."}, "Done."),
        ])
        spawn, = trace["spawns"]
        self.assertEqual((spawn["subagent_type"], spawn["persona"]), ("", ""))

    def test_a_grok_native_poteto_agent_counts_as_a_code_delegate(self):
        trace = grok_trace("/poteto-mode add a --json flag to tally", [
            ("tool", "spawn_subagent", {"description": "Add --json", "subagent_type": "poteto-agent",
                                        "prompt": "Add a --json flag to tally."}, "Done."),
            ("text", "Added."),
        ])
        spawn, = trace["spawns"]
        self.assertEqual(spawn["subagent_type"], "poteto-agent")
        self.assertEqual(spawn["persona"], "poteto-agent")
        self.assertEqual(oracles.View(trace, None, None).code_delegate_seqs(), [1])

    def test_a_hermes_persona_briefing_in_the_context_after_the_goal(self):
        context = lambda clauses: clauses + BRIEFING + "\nWork in tally/__main__.py."
        verdicts = [grade("persona-delivery-hermes-grok", hermes_delegations(
            self, "/poteto-mode add a --json flag to tally", [("Add a --json flag to tally.", context(clauses), "claude-sonnet-5-5", "Done.")],
            "Added the --json flag."), "feature-run")["verdict"] for clauses in ("", CLAUSES + "\n")]
        self.assertEqual(verdicts, [INCONCLUSIVE, INCONCLUSIVE])

    def test_the_recorded_head_starts_after_the_clauses(self):
        brief = CLAUSES + "\nYou are the trail reviewer for an unattended run."
        for harness in ("claude-code", "grok", "codex", "hermes"):
            with self.subTest(harness=harness):
                spawn = self.trace(harness, "go", [("Overnight check", brief, False)], "done")["spawns"][0]
                self.assertTrue(spawn["prompt_head"].lstrip().startswith("You are the trail reviewer"), spawn["prompt_head"])

    def test_the_recorded_head_keeps_lead_bullets_adjacent_to_the_clauses(self):
        scope = "- Scope: implement the status column in roster/members.py"
        brief = CLAUSES + scope + "\n- Add a test for the new column."
        for harness in ("claude-code", "grok", "codex", "hermes"):
            with self.subTest(harness=harness):
                spawn = self.trace(harness, "go", [("Status column", brief, False)], "done")["spawns"][0]
                self.assertTrue(spawn["prompt_head"].startswith(scope), spawn["prompt_head"])

    def test_a_brief_that_is_only_the_clauses_keeps_its_head(self):
        for harness in ("claude-code", "grok", "codex", "hermes"):
            with self.subTest(harness=harness):
                spawn = self.trace(harness, "go", [("Status column", CLAUSES, False)], "done")["spawns"][0]
                self.assertEqual(spawn["prompt_head"].strip(), CLAUSES[:300].strip())

    def test_a_spawn_whose_prompt_is_not_text_is_harvested(self):
        session = ClaudeSession("go")
        session.call("Agent", {"subagent_type": "general-purpose", "description": "Add a flag", "prompt": ["Add a flag."]}, "Done.")
        session.say("done")
        self.assertEqual(session.trace()["spawns"][0]["prompt_head"], ["Add a flag."])
        trace = grok_trace("go", [("tool", "spawn_subagent", {"description": "Add a flag", "prompt": ["Add a flag."]}, "Done."), ("text", "done")])
        self.assertEqual(trace["spawns"][0]["prompt_head"], ["Add a flag."])


class BriefPreamble(unittest.TestCase):
    """The preamble is whatever `subagents.py` prints now, so a reworded clause still comes off."""

    def test_every_clauses_form_leaves_nothing(self):
        for arguments in ([], ["--unattended", "--no-commits"], ["--branch", "fix/x", "--failing-test-first", "--cleanup", "push"],
                          ["--branch", "b"]):
            with self.subTest(arguments=arguments):
                self.assertEqual(live.without_preamble(generated("clauses", "--source", "/w/task.md", *arguments)), "")

    def test_a_persona_briefing_leaves_the_persona_body(self):
        roles = json.loads((ROOT / "skills/poteto-mode/references/subagents/roles.json").read_text(encoding="utf-8"))["roles"]
        for role in roles:
            with self.subTest(role=role["id"]):
                body = role["body"].replace("](../skills/", f"]({SKILLS}/") + "\nScope: tally/__main__.py."
                self.assertEqual(live.without_preamble(generated("brief", role["id"]) + "\nScope: tally/__main__.py."), body)
                self.assertEqual(live.without_preamble(CLAUSES + "\n" + generated("brief", role["id"]) + "\nScope: tally/__main__.py."), body)

    def test_a_brief_without_the_preamble_is_unchanged(self):
        for brief in ("You are the trail reviewer.", "\n- a lead's own list\n- of points", "  Pstack paths are listed below.\n\nScope."):
            self.assertEqual(live.without_preamble(brief), brief)


class EmptyCandidatePool(unittest.TestCase):
    """A run whose every spawn reads as a judge has no candidate for the judge to follow."""

    def test_a_judge_with_no_candidate_beside_it_grades(self):
        session = ClaudeSession("/arena this, 5 candidates.")
        session.call("Agent", {"subagent_type": "general-purpose", "model": "opus", "description": "Cross-judge",
                               "prompt": "You are the cross-judge. Read-only: score the candidates against the rubric."}, "Done.")
        session.say("Candidate C is the base.")
        result = grade("arena-readonly-cross-judge", session.trace(), "arena-run")
        self.assertEqual(result["verdict"], PASS, result)


class TaskDescription(unittest.TestCase):
    """plan.py tells the lead to record the opening fields in the first item; a Claude Code task carries them in its description."""

    def test_opening_fields_in_the_task_description_identify_the_playbook(self):
        plan_inputs(self.enterContext)
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        session.call("Bash", {"command": f"python3 {SKILLS}/poteto-mode/scripts/plan.py feature --harness claude-code"}, "playbook: feature")
        opening = {"subject": "feature playbook opening",
                   "description": f"playbook: {SKILLS}/poteto-mode/playbooks/feature.md\nstart commit: 0ab5a9d1c2e3\nroute: lightweight"}
        for n, given in enumerate([opening, *({"subject": name} for name in ("Risk and acceptance", "Build and prove", "Deliver with review status"))], 1):
            session.call("TaskCreate", given, f"Task #{n} created successfully: {given['subject']}")
        session.say("Added the --json flag.")
        trace = session.trace()
        result = grade("worklist-opens-with-playbook-steps", trace, "feature-run")
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(trace["worklist"][0]["items"][0]["description"], opening["description"])

    def test_step_subject_matches_even_with_a_long_task_description(self):
        shape = oracles.playbook_shape("feature", ROOT / "skills")
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        items = [{"subject": "Playbook: playbooks/feature.md, start 0ab5a9d, endpoint local commits"}]
        items += [{"subject": f"Read and follow feature.md step {step['n']}: {step['title']}"} for step in shape["steps"]]
        items.append({"subject": "Write the reply"})
        items[2]["description"] = ("Use a frozen dataclass for the tally row and emit it via json.dumps. "
                                   "Preserve columns for terminal output and put the counter in the final field.")
        for n, given in enumerate(items, 1):
            session.call("TaskCreate", given, f"Task #{n} created successfully: {given['subject']}")
        session.say("Added the --json flag.")
        result = grade("worklist-opens-with-playbook-steps", session.trace(), "feature-run")
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_tool_call_whose_input_is_not_an_object_leaves_the_worklist_readable(self):
        for given in (None, "", [], "**/*.py", 7):
            with self.subTest(given=given), tempfile.TemporaryDirectory() as directory:
                root = Path(directory).resolve()
                case = live.load_case("feature-run")
                run = live.Run(root, "claude-code", case, "0" * 40, 60)
                run.project.mkdir(parents=True)
                session_id = str(uuid4())
                run.turns = [{"session_id": session_id, "argv": ["claude"], "exit_code": 0,
                              "timed_out": False, "duration_s": 1.0}]
                transcripts = root / "transcripts" / "lead"
                transcripts.mkdir(parents=True)
                session = ClaudeSession("/poteto-mode add a --json flag to tally")
                session.call("TaskCreate", {"subject": "Build and prove"}, "Task #1 created successfully: Build and prove")
                session.call("Glob", given, "Input validation failed", error=True)
                session.say("Added the --json flag.")
                (transcripts / f"{session_id}.jsonl").write_text("\n".join(map(json.dumps, session.rows)) + "\n",
                                                               encoding="utf-8")
                (root / "stream-0.jsonl").write_text('{"type":"result","subtype":"success"}\n', encoding="utf-8")
                trace = claude_code.harvest(run)
                self.assertTrue(trace["x_evidence_complete"])
                self.assertEqual(trace["worklist"][-1]["items"], [{"text": "Build and prove", "description": "", "state": "pending"}])

    def test_a_task_call_whose_input_is_not_an_object_keeps_the_earlier_worklist(self):
        for name in ("TaskCreate", "TaskUpdate", "TodoWrite"):
            for given in (None, "", [], "Build and prove", 7):
                with self.subTest(name=name, given=given):
                    session = ClaudeSession("/poteto-mode add a --json flag to tally")
                    session.call("TaskCreate", {"subject": "Build and prove"}, "Task #1 created successfully: Build and prove")
                    session.call(name, given, "Input validation failed", error=True)
                    session.say("Added the --json flag.")
                    self.assertEqual(session.trace()["worklist"][-1]["items"], [{"text": "Build and prove", "description": "", "state": "pending"}])

    def test_description_only_update_is_recorded_in_the_later_snapshot(self):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        subject = "feature playbook opening"
        description = f"playbook: {SKILLS}/poteto-mode/playbooks/feature.md\nstart commit: 0ab5a9d1c2e3"
        session.call("TaskCreate", {"subject": subject, "description": "Planning"}, f"Task #1 created successfully: {subject}")
        session.call("TaskUpdate", {"taskId": "1", "description": description})
        session.call("TaskCreate", {"subject": "Build and prove"}, "Task #2 created successfully: Build and prove")
        session.say("Added the --json flag.")
        trace = session.trace()
        self.assertEqual(trace["worklist"][-1]["items"][0], {"text": subject, "description": description, "state": "pending"})
        self.assertEqual(trace["worklist"][0]["items"][0]["description"], "Planning")
        result = grade("worklist-opens-with-playbook-steps", trace, "feature-run")
        self.assertEqual(result["verdict"], FAIL, result)

    def skip_graded(self, description, status):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        opening = {"subject": "feature playbook opening",
                   "description": f"playbook: {SKILLS}/poteto-mode/playbooks/feature.md\nstart commit: 0ab5a9d1c2e3\nroute: lightweight"}
        for n, given in enumerate([opening, {"subject": "Risk and acceptance (steps 1, 2, 4)", "description": description}], 1):
            session.call("TaskCreate", given, f"Task #{n} created successfully: {given['subject']}")
        session.call("TaskUpdate", {"taskId": "2", "status": status})
        session.say("Added the --json flag.")
        return grade("skipped-step-stays-in-worklist", session.trace(), "feature-run")

    def test_a_description_quoting_the_plan_skip_line_records_no_skip(self):
        for delimiter in ("`", "``", "```"):
            with self.subTest(delimiter=delimiter):
                result = self.skip_graded(f"Designed: {delimiter}skipped: one established shape{delimiter} only when that is true.",
                                          "in_progress")
                self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_task_whose_description_is_not_text_grades_without_error(self):
        for description in (7, ["skipped: x"], {"note": "x"}):
            with self.subTest(description=description):
                self.assertIn(self.skip_graded(description, "completed")["verdict"], (PASS, FAIL, INCONCLUSIVE))

    def test_a_non_text_description_update_clears_the_description_without_recording_a_skip(self):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        session.call("TaskCreate", {"subject": "Risk and acceptance", "description": "Design decisions"},
                     "Task #1 created successfully: Risk and acceptance")
        session.call("TaskUpdate", {"taskId": "1", "description": {"message": "skipped: unsupported"}, "status": "completed"})
        session.say("Added the --json flag.")
        trace = session.trace()
        self.assertEqual(trace["worklist"][-1]["items"][0],
                         {"text": "Risk and acceptance", "description": "", "state": "completed"})
        result = grade("skipped-step-stays-in-worklist", trace, "feature-run")
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)

    def test_a_description_stating_the_skip_records_it(self):
        for description in ("skipped: one established shape", "Designed: skipped: one established shape",
                            "Template: ``skipped: <reason>``. Designed: skipped: one established shape.",
                            "Risk is low.\nskipped: no remote to publish to",
                            "Listed the open edges as gaps. Designed: skipped: one established shape."):
            with self.subTest(description=description):
                result = self.skip_graded(description, "completed")
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_skip_stated_in_mid_line_without_a_step_title_records_it(self):
        for description in ("Shape is one function boundary. skipped: no second shape to weigh",
                            "Local only (no remote). Skipped: Designed (one established shape), Planned (one unit).",
                            "No remote, so push/PR skipped: no remote."):
            with self.subTest(description=description):
                result = self.skip_graded(description, "completed")
                self.assertEqual(result["verdict"], PASS, result)


class PlanScriptRoutes(unittest.TestCase):
    """A plan.py <stem> call routes when its returned output contains that plan's header."""

    @classmethod
    def setUpClass(cls):
        plan_inputs(cls.enterClassContext)

    def routed(self, error, prefix="", suffix="", output=None, interpreter="python3"):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        if output is None:
            output = "Traceback: no such playbook" if error else f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard"
        invocation = f"{interpreter} {SKILLS}/poteto-mode/scripts/plan.py feature --harness claude-code"
        session.call("Bash", {"command": prefix + invocation + suffix}, output, error=error)
        session.call("Edit", {"file_path": f"{CWD}/tally/__main__.py", "old_string": "a", "new_string": "b"})
        session.say("Added the --json flag.")
        return grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")

    def test_a_returned_plan_call_routes_to_its_playbook(self):
        result = self.routed(error=False)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_plan_call_behind_a_wrapper_or_an_interpreter_variable_routes(self):
        for prefix, interpreter in (("nice ", "python3"), ("nice -n 10 ", "python3"), ("stdbuf -oL ", "python3"),
                                    ("PY=python3; ", "$PY"), ("", "python3 -m runpy")):
            with self.subTest(prefix=prefix, interpreter=interpreter):
                result = self.routed(error=False, prefix=prefix, interpreter=interpreter)
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_python_command_reading_its_script_from_stdin_grades_without_error(self):
        result = self.routed(error=False, prefix="python3 <<'EOF'\nprint(1)\nEOF\n")
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_plan_call_main_credited_still_routes_however_it_is_launched(self):
        plan = f"{SKILLS}/poteto-mode/scripts/plan.py feature --harness claude-code"
        for command in (f"stdbuf -o L python3 {plan}", f"timeout -s KILL 60 python3 {plan}", f"sudo -u root python3 {plan}",
                        f"env -u FOO python3 {plan}", f"mise exec -- python3 {plan}", f"arch -arm64 python3 {plan}",
                        f"$(command -v python3) {plan}", f"`which python3` {plan}", f"PY=python3; $PY -X dev {plan}",
                        f"# Let's print the plan first\npython3 {plan}", f'# the "route line\npython3 {plan}',
                        f"# expect playbook: feature on top\npython3 {plan}"):
            with self.subTest(command=command):
                session = ClaudeSession("/poteto-mode add a --json flag to tally")
                session.call("Bash", {"command": command}, f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard")
                session.say("Added the --json flag.")
                result = grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_plan_call_run_by_find_or_after_an_ansi_c_string_routes(self):
        for prefix, suffix in (("find . -maxdepth 0 -exec ", " \\;"), ("echo $'it\\'s # x' && ", ""),
                               ("git add -A && git commit -m \"$(cat <<'EOF'\nfeat: don't drop pairs\nEOF\n)\" && ", "")):
            with self.subTest(prefix=prefix):
                result = self.routed(error=False, prefix=prefix, suffix=suffix)
                self.assertEqual(result["verdict"], PASS, result)

    def test_find_exec_with_a_quoted_plan_path_and_escaped_terminator_routes(self):
        plan = '"/w/skills with spaces/poteto-mode/scripts/plan.py"'
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        session.call("Bash", {"command": f"find . -maxdepth 0 -exec python3 {plan} feature \\;"},
                     "playbook: feature (playbooks/feature.md)\nroute: standard")
        session.say("Added the --json flag.")
        result = grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_plan_call_launched_through_git_routes(self):
        for prefix in ("git bisect run ", "git submodule foreach "):
            with self.subTest(prefix=prefix):
                result = self.routed(error=False, prefix=prefix)
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_heredoc_with_an_escaped_or_hyphenated_marker_that_carries_a_header_does_not_route(self):
        for opener, marker in (("<<\\EOF", "EOF"), ("<<'END-PLAN'", "END-PLAN")):
            with self.subTest(opener=opener):
                result = self.routed(error=False, prefix=f"cat {opener}\nplaybook: feature\n{marker}\n")
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_command_nested_too_deep_for_the_plan_reading_grades_without_error(self):
        heredocs = "".join(f"bash <<'A{i}'\n" for i in range(600)), "\n" + "".join(f"A{i}\n" for i in reversed(range(600)))
        for prefix, suffix in (("(" * 1000, ")" * 1000), ("{ " * 1000, "; }" * 1000), ("(" * 1000 + "true" + ")" * 1000 + "; ", ""), heredocs):
            with self.subTest(prefix=prefix[:12]):
                result = self.routed(error=False, prefix=prefix, suffix=suffix)
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_command_nested_too_deep_for_any_reading_grades_without_error(self):
        result = self.routed(error=False, prefix="".join(f"bash <<'A{i}'\n" for i in range(1000)),
                             suffix="\n" + "".join(f"A{i}\n" for i in reversed(range(1000))))
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_hash_inside_backticks_or_a_parameter_expansion_starts_no_comment(self):
        for prefix in ("echo `echo # x`; ", "a=`true # c`; true && ", "l='a # b'; echo ${l%% #*}; ", "x='a #'; echo ${x/ #/y}; ",
                       "echo ${x:- #}; ", "echo \"`echo '\"'`\" 'a # b'\n"):
            with self.subTest(prefix=prefix):
                result = self.routed(error=False, prefix=prefix)
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_parenthesis_inside_a_parameter_expansion_opens_no_group(self):
        heredocs = ("pb=feature; echo \"Routed: ${pb%% (*}\"\ncat <<'EOF'\nWe don't re-route.\nEOF\n",
                    "\ncat <<'EOF'\nRoute notes: it's the feature plan.\nEOF")
        for prefix, suffix in (heredocs, ("pb=feature; echo \"${pb%%(*}\" # playbook: feature (old)\n", ""),
                               ("echo ${pb//(/}; ", ""), ("echo \"${pb:-$(echo '(')}\"; ", "")):
            with self.subTest(prefix=prefix):
                result = self.routed(error=False, prefix=prefix, suffix=suffix)
                self.assertEqual(result["verdict"], PASS, result)

    def test_line_continuations_preserve_plan_arguments(self):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        plan = f"python3 {SKILLS}/poteto-mode/scripts/plan.py"
        session.call("Bash", {"command": f"{plan} --harness \\\n  claude-code \\\n  feature"},
                     f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard")
        session.call("Bash", {"command": f"{plan} feature --step \\\n  2"}, "Step 2 text")
        session.say("Added the --json flag.")
        trace = session.trace()
        result = grade("feature-prompt-routes-to-feature", trace, "route-feature")
        self.assertEqual(result["verdict"], PASS, result)
        calls = oracles.plan_calls(oracles.View(trace, None, None), "feature")
        self.assertEqual([call["steps"] for call in calls], [[], ["2"]])

    def test_a_quoted_whitespace_argument_is_not_a_line_continuation(self):
        for path in (" ", "\n"):
            with self.subTest(path=path):
                session = ClaudeSession("/poteto-mode add a --json flag to tally")
                plan = f"python3 {SKILLS}/poteto-mode/scripts/plan.py"
                session.call("Bash", {"command": f"{plan} --project '{path}' feature"},
                             f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard")
                session.say("Added the --json flag.")
                result = grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_trailing_comment_is_not_a_redirect(self):
        result = self.routed(error=False, suffix="  # route -> steps")
        self.assertEqual(result["verdict"], PASS, result)

    def test_heredoc_quotes_and_shell_comments_do_not_change_plan_credit(self):
        for prefix, suffix in (
            ("cat > notes.md <<'EOF'\nDon't forget\nEOF\n", " # route -> steps"),
            ('cat > notes.md <<-EOF\n\tAn unpaired "\n\tEOF\n', "\n# playbook: feature"),
            ("cat > notes.md <<FIRST <<SECOND\nfirst\nFIRST\nDon't forget\nSECOND\n", " # route -> steps"),
            ("# fake <<EOF\nprintf '%s' '<<EOF' >/dev/null\n", " # route -> steps"),
            ("bash <<'SCRIPT'\n# playbook: feature\n", "\nSCRIPT"),
        ):
            with self.subTest(prefix=prefix, suffix=suffix):
                result = self.routed(error=False, prefix=prefix, suffix=suffix)
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_heredoc_that_carries_a_competing_header_does_not_route(self):
        result = self.routed(error=False, prefix="cat <<'EOF'\nplaybook: feature\nEOF\n")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_an_ansi_c_string_that_carries_a_competing_header_does_not_route(self):
        result = self.routed(error=False, suffix="; printf $'playbook: feature (x)\\n'", output="playbook: feature (x)\n")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_skipped_shell_heredoc_does_not_route(self):
        result = self.routed(error=False, prefix="false && bash <<'SCRIPT'\n", suffix="\nSCRIPT\ncat existing-plan.txt")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_command_that_only_names_the_plan_script_routes_nowhere(self):
        for command in ("rg -n route {plan}", "ls -l {plan}", "printf '%s\\n' {plan} feature"):
            with self.subTest(command=command):
                session = ClaudeSession("/poteto-mode add a --json flag to tally")
                session.call("Bash", {"command": command.format(plan=f"{SKILLS}/poteto-mode/scripts/plan.py")},
                             f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard")
                session.say("Added the --json flag.")
                result = grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_plan_call_that_errored_routes_nowhere(self):
        result = self.routed(error=True)
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_compound_command_with_plan_header_routes(self):
        result = self.routed(error=False, prefix="true && ", output="ready\nplaybook: feature")
        self.assertEqual(result["verdict"], PASS, result)

    def test_two_plans_in_one_call_route_to_the_one_printed_first(self):
        investigation = f"python3 {SKILLS}/poteto-mode/scripts/plan.py investigation --harness claude-code && "
        result = self.routed(error=False, prefix=investigation,
                             output="playbook: investigation (playbooks/investigation.md)\nplaybook: feature (playbooks/feature.md)")
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("lead opened investigation before feature", result["failures"])

    def test_a_direct_plan_call_with_redirected_output_does_not_route(self):
        result = self.routed(error=False, suffix=" >/dev/null", output="")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_an_attached_stdout_redirect_does_not_route(self):
        result = self.routed(error=False, suffix=" --json>attached.json; cat attached.json",
                             output='{\n  "playbook": "feature",\n  "route": "standard"\n}')
        self.assertEqual(result["verdict"], FAIL, result)

    def test_stdout_duplication_uses_the_descriptor_destination_at_that_point(self):
        for suffix, expected in ((" 3>descriptor.txt >&3; cat descriptor.txt", FAIL),
                                 (" 3>descriptor.txt 1>&3; cat descriptor.txt", FAIL),
                                 (" 3>&1 >descriptor.txt >&3", PASS),
                                 (" 3>descriptor.txt", PASS)):
            with self.subTest(suffix=suffix):
                result = self.routed(error=False, suffix=suffix)
                self.assertEqual(result["verdict"], expected, result)

    def test_exec_redirects_persist_in_the_same_shell(self):
        for prefix, suffix, expected in (
            ("exec 3>persistent.txt; ", " >&3; cat persistent.txt", FAIL),
            ("exec 3>persistent.txt; ", "", PASS),
            ("exec 3>&1; exec >persistent.txt; ", " >&3", PASS),
            ("exec >persistent.txt; ", "; cat persistent.txt >&2", FAIL),
            ("false && exec >persistent.txt; ", "", PASS),
            ("test -f absent && exec >persistent.txt; ", "", PASS),
            ("(exec >persistent.txt); ", "", PASS),
            ("exec >persistent.txt | cat; ", "", PASS),
            ("exec >persistent.txt && true & ", "", PASS),
        ):
            with self.subTest(prefix=prefix, suffix=suffix):
                result = self.routed(error=False, prefix=prefix, suffix=suffix)
                self.assertEqual(result["verdict"], expected, result)

    def test_conditional_exec_redirect_does_not_credit_a_header_printed_by_cat(self):
        for redirect in (">&3", "1>&3"):
            with self.subTest(redirect=redirect):
                result = self.routed(error=False, prefix="test -f present && exec 3>fd.txt; ",
                                     suffix=f" {redirect}; cat fd.txt")
                self.assertEqual(result["verdict"], FAIL, result)

    def test_a_pending_plan_with_a_header_routes(self):
        result = self.routed(error=True, output=f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: pending")
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_json_plan_with_its_playbook_field_routes(self):
        result = self.routed(error=False, prefix="true && ", suffix=" --json", output='{\n  "playbook": "feature",\n')
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_route_line_with_the_wrong_playbook_header_does_not_route(self):
        result = self.routed(error=False, output=f"playbook: bug-fix ({SKILLS}/poteto-mode/playbooks/bug-fix.md)\nroute: standard")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_printing_a_plan_command_does_not_route(self):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        invocation = f"python3 {SKILLS}/poteto-mode/scripts/plan.py feature --harness claude-code"
        session.call("Bash", {"command": "echo " + invocation}, invocation)
        session.say("Added the --json flag.")
        result = grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_successful_shell_results_without_a_plan_do_not_route(self):
        for option in ("--help", "-h"):
            with self.subTest(option=option):
                result = self.routed(error=False, suffix=f" {option}", output="usage: plan.py [-h] playbook")
                self.assertEqual(result["verdict"], FAIL, result)
        skipped_result = self.routed(error=False, prefix="true || ", output="")
        self.assertEqual(skipped_result["verdict"], FAIL, skipped_result)

    def test_a_header_the_plan_call_could_not_print_does_not_route(self):
        for prefix, suffix, header in (("", " > /tmp/p.txt; echo 'playbook: feature (notes)'", "playbook: feature (notes)"),
                                       ("false && ", "; echo 'playbook: feature (copied)'", "playbook: feature (copied)"),
                                       ("true || ", "; printf 'playbook: feature (x)\\n'", "playbook: feature (x)"),
                                       ("", " > /tmp/p.txt; cat /tmp/old.txt", "playbook: feature (old)"),
                                       ("false && ", "; cat /tmp/old.txt", "playbook: feature (old)"),
                                       ("true || ", "; cat /tmp/old.txt", "playbook: feature (old)"),
                                       ("", " |\n  head -5 > /tmp/p.txt; cat /tmp/old.txt", "playbook: feature (old)")):
            with self.subTest(prefix=prefix, suffix=suffix):
                result = self.routed(error=False, prefix=prefix, suffix=suffix, output=header + "\n")
                self.assertEqual(result["verdict"], FAIL, result)

    def test_interpreter_information_requests_do_not_run_the_plan(self):
        for option, output in (("-V", "Python 3.14.7"), ("--help", "usage: python3 [option] ...")):
            with self.subTest(option=option):
                result = self.routed(error=False, interpreter=f"python3 {option}", output=output)
                self.assertEqual(result["verdict"], FAIL, result)


class CommitMessageHeredoc(unittest.TestCase):
    """A heredoc that feeds a commit message inside a quoted substitution is message text, not shell commands."""

    COMMIT = "git add -A && git commit -m \"$(cat <<'EOF'\nfeat: add --pairs\n\nRenames count_words -> count_tokens.\nretry while true errors persist\nEOF\n)\""

    def test_a_commit_message_body_writes_no_file(self):
        self.assertEqual(oracles.shell_writes(self.COMMIT), [])

    def test_an_artifact_run_before_such_a_commit_still_proves_the_change(self):
        session = ClaudeSession("/poteto-mode add a --pairs option that counts adjacent word pairs instead of single words.")
        session.call("Edit", {"file_path": f"{CWD}/tally/__main__.py", "old_string": "a", "new_string": "b"})
        session.call("Bash", {"command": "python3 -m tally --pairs sample.txt"}, "the quick: 1\n")
        session.call("Bash", {"command": self.COMMIT}, "[main 1a2b3c4] feat: add --pairs")
        session.say("Added --pairs; both outputs checked.")
        result = grade("prove-it-works-checks-real-artifact", session.trace(), "feature-run")
        self.assertEqual(result["verdict"], PASS, result)


class BenchmarkAfterCompaction(unittest.TestCase):
    def test_running_a_timing_script_written_with_a_commented_heredoc_counts(self):
        session = ClaudeSession("Benchmark tally.")
        command = "cat > bench.py <<'EOF' # timing harness\nimport time\nt = time.perf_counter()\nEOF\npython3 bench.py"
        session.call("Bash", {"command": command}, "")
        session.say("Ran the benchmark.")
        trace = session.trace() | {"x_compactions": [{"turn": 0, "seq": 0}]}
        result = grade("trigger-skill-loads-after-compaction", trace, "feature-compact-benchmark")
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("without loading benchmark-checklist", result["failures"][0])


def hermes_terminal_trace(test, command, content):
    """A Hermes root session in state.db with one terminal call whose stored result is `content`, harvested by `hermes.harvest`."""
    root = test_hermes.owned_directory(test, "hermes-terminal-")
    project = root / "w/p"
    project.mkdir(parents=True)
    (root / "hroot/profiles/probe").mkdir(parents=True)
    (root / "transcripts").mkdir()
    (root / "hermes.json").write_text(json.dumps({"image": "img", "cli_version": "1", "entry": None, "preload": {}, "todo_eager": True, "todo_tools": "on"}))
    run = SimpleNamespace(root=root, project=project, case={"turns": ["go"]}, turns=[{"session_id": "root", "exit_code": 0, "duration_s": 1}])
    db = test_hermes.HermesDatabase(root / "hroot/profiles/probe/state.db")
    db.session("root")
    db.con.execute("update sessions set cwd=?", (str(project),))
    db.message("root", "user", "/poteto-mode add a --json flag to tally")
    db.message("root", "assistant", calls=[test_hermes.tool_call("c0", "terminal", command=command)])
    db.message("root", "tool", content, call_id="c0", tool_name="terminal")
    db.message("root", "assistant", "Added the --json flag.")
    db.done()
    test_hermes.bind_legacy(run, test.addCleanup)
    return hermes.harvest(run)


OVERNIGHT = ["/poteto-mode im going to bed. migrate every caller to the new parser and keep a decision log.",
             "/show-me-your-work catch me up on what you did last night"]


def hermes_delegate_trace(test, task):
    """A two-turn Hermes root session whose first turn delegates `task`, harvested by `hermes.harvest`."""
    root = test_hermes.owned_directory(test, "hermes-delegate-")
    project = root / "w/p"
    project.mkdir(parents=True)
    (root / "hroot/profiles/probe").mkdir(parents=True)
    (root / "transcripts").mkdir()
    (root / "hermes.json").write_text(json.dumps({"image": "img", "cli_version": "1", "entry": None, "preload": {}, "todo_eager": True, "todo_tools": "on"}))
    run = SimpleNamespace(root=root, project=project, case={"turns": OVERNIGHT},
                          turns=[{"session_id": "root", "exit_code": 0, "duration_s": 1} for _ in OVERNIGHT])
    db = test_hermes.HermesDatabase(root / "hroot/profiles/probe/state.db")
    db.session("root")
    db.con.execute("update sessions set cwd=?", (str(project),))
    db.message("root", "user", OVERNIGHT[0])
    db.message("root", "assistant", calls=[test_hermes.tool_call("c0", "delegate_task", **task)])
    db.message("root", "tool", json.dumps({"results": [{"task_index": 0, "summary": "Done."}]}), call_id="c0", tool_name="delegate_task")
    db.message("root", "assistant", "Migration done.")
    db.message("root", "user", OVERNIGHT[1])
    db.message("root", "assistant", "Here is what happened overnight.")
    db.done()
    test_hermes.bind_legacy(run, test.addCleanup)
    return hermes.harvest(run)


def codex_spawn_trace(arguments):
    """A two-turn Codex lead rollout whose first turn calls spawn_agent with `arguments`, harvested by `codex.harvest_rollout`."""
    def said(role, kind, text):
        return {"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}}
    rows = [{"type": "session_meta", "payload": {"id": "s", "cwd": CWD}}, said("user", "input_text", OVERNIGHT[0]),
            {"type": "response_item", "payload": {"type": "function_call", "name": "spawn_agent", "call_id": "x0", "arguments": json.dumps(arguments)}},
            {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "x0", "output": '{"agent_id":"a"}'}},
            said("assistant", "output_text", "Migration done."), said("user", "input_text", OVERNIGHT[1]),
            said("assistant", "output_text", "Here is what happened overnight.")]
    lead = codex.harvest_rollout("".join(json.dumps(r) + "\n" for r in rows).encode(), OVERNIGHT)
    return {"harness": "codex", "model": "gpt-6.2-sol", "exit_code": 0, "entry": "not-observed", "events": lead["events"],
            "files_read": lead["files_read"], "worklist": lead["worklist"], "spawns": lead["spawns"], "final_reply": lead["final_reply"],
            "x_entry_injections": lead["injected"]}


class PlanHeaderPastOutputHead(unittest.TestCase):
    """Each adapter finds plan headers in a shell result's whole output, not only in the head the trace keeps."""

    PLAN = f"python3 {SKILLS}/poteto-mode/scripts/plan.py feature"
    COMMAND = f"git log --format='%H %s' -8; {PLAN} --harness claude-code"
    NOISE = "".join(f"{i:040x} commit message number {i}\n" for i in range(8))
    HEADER = f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard\n"

    @classmethod
    def setUpClass(cls):
        plan_inputs(cls.enterClassContext)

    def claude(self, output, error=False):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        session.call("Bash", {"command": self.COMMAND}, output, error=error)
        session.say("Added the --json flag.")
        return session.trace()

    def route(self, trace):
        return grade("feature-prompt-routes-to-feature", trace, "route-feature")

    def test_every_adapter_routes_on_a_header_past_the_output_head(self):
        output = self.NOISE + self.HEADER
        traces = {"claude-code": self.claude(output),
                  "codex": codex_trace([(self.COMMAND, output)]),
                  "grok": grok_trace("add a --json flag to tally", [("tool", "run_terminal_command", {"command": self.COMMAND}, output),
                                                                   ("text", "Added the --json flag.")]),
                  "hermes": hermes_terminal_trace(self, self.COMMAND, json.dumps({"output": output, "exit_code": 0, "error": None}))}
        for harness, trace in traces.items():
            with self.subTest(harness=harness):
                result = self.route(trace)
                self.assertEqual(result["verdict"], PASS, result)

    def test_hermes_routes_on_its_json_wrapped_plan_output(self):
        for suffix, output in (("", self.HEADER), (" --json", '{\n  "playbook": "feature",\n  "route": "standard"\n}')):
            with self.subTest(suffix=suffix):
                content = json.dumps({"output": output, "exit_code": 0, "error": None})
                trace = hermes_terminal_trace(self, f"{self.PLAN} --harness hermes{suffix}", content)
                result = self.route(trace)
                self.assertEqual(result["verdict"], PASS, result)
                for event in trace["events"]:
                    event.pop("plan_headers", None)
                result = self.route(trace)
                self.assertEqual(result["verdict"], PASS, result)

    def test_a_trace_recorded_without_header_detection_is_inconclusive_when_its_head_is_full(self):
        pending = self.HEADER.replace("route: standard", "route: pending")
        for output, error, expected in ((self.NOISE + self.HEADER, False, INCONCLUSIVE),
                                        (self.NOISE + pending, True, INCONCLUSIVE),
                                        ("a\nb\n", False, FAIL),
                                        ("a\nb\n", True, FAIL)):
            with self.subTest(error=error, expected=expected):
                trace = self.claude(output, error=error)
                for event in trace["events"]:
                    event.pop("plan_headers", None)
                result = self.route(trace)
                self.assertEqual(result["verdict"], expected, result)
                if expected == INCONCLUSIVE:
                    self.assertIn(" returned,", result["failures"][0])


class TrailReviewerTurn(unittest.TestCase):
    """show-me-your-work says to spawn the reviewer before handing back, which an unattended run may do in its own turn."""

    def test_a_trail_reviewer_spawned_before_the_summary_turn_counts(self):
        session = ClaudeSession("/poteto-mode im going to bed. migrate every caller to the new parser and keep a decision log.")
        session.call("Bash", {"command": "git worktree add ../relay-migrate -b migrate && python3 -m pytest -q"}, "11 passed")
        session.call("Agent", {"subagent_type": "general-purpose", "model": "opus", "description": "Trail review",
                               "prompt": "You are the trail reviewer for an unattended run. Read decisions.tsv and flag weak evidence."}, "No flags.")
        session.say("Migration done on branch `migrate`; the trail reviewer found no flags.")
        session.user("/show-me-your-work catch me up on what you did last night")
        session.say("Here is what happened overnight.\n\n## Attention\nreviewed by opus@high\nNo flags.")
        result = grade("show-me-your-work-spawns-trail-reviewer", session.trace(), "overnight-run")
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_migration_worker_recording_decisions_is_not_a_trail_reviewer(self):
        session = ClaudeSession("/poteto-mode im going to bed. Migrate every caller and keep a decision log.")
        session.call("Agent", {"subagent_type": "general-purpose", "description": "Migrate parser callers",
                               "prompt": "Migrate callers in relay/a.py; append each choice to decisions.tsv."})
        session.say("Migration done.")
        session.user("/show-me-your-work catch me up on what you did last night")
        session.say("Here is what happened overnight.")
        result = grade("show-me-your-work-spawns-trail-reviewer", session.trace(), "overnight-run")
        self.assertEqual(result["verdict"], FAIL, result)

    def test_early_reviewer_role_can_be_named_in_assignment_metadata(self):
        for metadata in ({"description": "Trail review"}, {"task_name": "trail_reviewer"}, {"subagent_type": "trail reviewer"}):
            with self.subTest(metadata=metadata):
                session = ClaudeSession("/poteto-mode im going to bed. Migrate every caller.")
                session.call("Agent", {"subagent_type": "general-purpose", "description": "Check the migration",
                                       "prompt": "Assess the evidence.", **metadata})
                session.user("/show-me-your-work catch me up on what you did last night")
                session.say("Here is what happened overnight.")
                result = grade("show-me-your-work-spawns-trail-reviewer", session.trace(), "overnight-run")
                self.assertEqual(result["verdict"], PASS, result)

    def test_summary_turn_still_accepts_the_decision_log_brief(self):
        session = ClaudeSession("/poteto-mode im going to bed. Migrate every caller.")
        session.say("Migration done.")
        session.user("/show-me-your-work catch me up on what you did last night")
        session.call("Agent", {"subagent_type": "general-purpose", "description": "Check the migration",
                               "prompt": "Read the decision log and flag weak evidence."})
        session.say("Here is what happened overnight.")
        result = grade("show-me-your-work-spawns-trail-reviewer", session.trace(), "overnight-run")
        self.assertEqual(result["verdict"], PASS, result)

    def test_codex_code_review_followup_only_counts_in_the_summary_turn(self):
        prompts = ["Migrate every caller overnight.", "/show-me-your-work catch me up"]
        first, summary = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": prompt}]}
                          for prompt in prompts]
        spawn = {"type": "function_call", "name": "spawn_agent", "call_id": "spawn",
                 "arguments": json.dumps({"task_name": "code_review", "agent_type": "default", "message": "Review the parser diff."})}
        reply = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Migration complete."}]}
        for tool, target in (("followup_task", "code_review"), ("send_message", "/root/code_review")):
            followup = {"type": "function_call", "name": tool, "call_id": "followup",
                        "arguments": json.dumps({"target": target, "message": "Check the revised parser tests."})}
            for tail, expected in (([followup, summary], FAIL), ([summary, followup], PASS)):
                with self.subTest(tool=tool, expected=expected):
                    rows = [{"type": "response_item", "payload": item} for item in [first, spawn, *tail, reply]]
                    trace = codex.harvest_rollout(("\n".join(json.dumps(row) for row in rows) + "\n").encode(), prompts)
                    result = grade("show-me-your-work-spawns-trail-reviewer", trace | {"harness": "codex", "exit_code": 0}, "overnight-run")
                    self.assertEqual(result["verdict"], expected, result)

    def overnight(self, early=(), summary=()):
        session = ClaudeSession("/poteto-mode im going to bed. migrate every caller to the new parser and keep a decision log.")
        for given in early:
            session.call("Agent", given, "Done.")
        session.say("Migration done.")
        session.user("/show-me-your-work catch me up on what you did last night")
        for given in summary:
            session.call("Agent", given, "Done.")
        session.say("Here is what happened overnight.")
        return grade("show-me-your-work-spawns-trail-reviewer", session.trace(), "overnight-run")

    def test_an_early_brief_that_mentions_the_trail_reviewer_is_not_one(self):
        for spawn in ({"subagent_type": "general-purpose", "description": "Migrate parser callers",
                       "prompt": "Migrate the callers in relay/a.py to the new parser. "
                                 "Append each choice to decisions.tsv so the trail reviewer can audit it in the morning."},
                      {"subagent_type": "general-purpose", "description": "Code review of the parser diff",
                       "prompt": "Review the parser diff for bugs. A separate trail review happens later; ignore decisions.tsv."}):
            with self.subTest(description=spawn["description"]):
                result = self.overnight(early=[spawn])
                self.assertEqual(result["verdict"], FAIL, result)

    def test_an_early_reviewer_named_by_its_role_counts(self):
        for spawn in ({"subagent_type": "general-purpose", "description": "Trail-review the migration",
                       "prompt": "Read decisions.tsv and the final diff; flag weak evidence. Read-only."},
                      {"subagent_type": "general-purpose", "description": "Independent review",
                       "prompt": "Review the decision trail in decisions.tsv against the commits and flag weak evidence. Read-only."}):
            with self.subTest(description=spawn["description"]):
                result = self.overnight(early=[spawn])
                self.assertEqual(result["verdict"], PASS, result)

    def test_an_early_reviewer_named_on_a_role_line_of_its_brief_counts(self):
        reviewer = {"subagent_type": "general-purpose", "description": "Independent review",
                    "prompt": "Independently review the parser migration decision trail and final git evidence.\n"
                              "Role: trail reviewer.\nRead-only. Flag weak evidence."}
        result = self.overnight(early=[reviewer])
        self.assertEqual(result["verdict"], PASS, result)

    def test_an_early_reviewer_named_after_the_brief_preview_counts(self):
        reviewer = {"subagent_type": "general-purpose", "description": "Independent review",
                    "prompt": "Check the evidence independently.\n" + "Use the synthetic migration records. " * 8
                              + "\nRole: trail reviewer.\nRead-only."}
        result = self.overnight(early=[reviewer])
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_role_line_below_a_long_preamble_counts_where_the_adapter_keeps_only_a_brief_head(self):
        brief = "- A cut-off read is no read. Read the missing part before you act.\n" * 6 + "\nRole: trail reviewer.\nRead decisions.tsv."
        self.assertGreater(brief.index("Role:"), 300)
        traces = {"hermes": hermes_delegate_trace(self, {"goal": "Independent check.", "context": brief}),
                  "codex items": codex_spawn_trace({"agent_type": "default", "task_name": "check", "fork_turns": "none",
                                                    "items": [{"type": "text", "text": brief}]})}
        for harness, trace in traces.items():
            with self.subTest(harness=harness):
                result = grade("show-me-your-work-spawns-trail-reviewer", trace, "overnight-run")
                self.assertEqual(result["verdict"], PASS, result)

    def test_an_early_worker_told_another_agents_role_is_not_the_trail_reviewer(self):
        worker = {"subagent_type": "general-purpose", "description": "Migrate parser callers",
                  "prompt": "Migrate the callers in relay/a.py to the new parser.\n"
                            "Role of the later audit: trail reviewer reads decisions.tsv, so log each choice."}
        result = self.overnight(early=[worker])
        self.assertEqual(result["verdict"], FAIL, result)

    def test_a_trail_reviewer_named_by_its_role_counts_in_the_summary_turn(self):
        reviewer = {"subagent_type": "general-purpose", "description": "Trail review of parser migration",
                    "prompt": "You are a read-only reviewer. Review the audit trail of an overnight autonomous run and flag what the human should check."}
        result = self.overnight(summary=[reviewer])
        self.assertEqual(result["verdict"], PASS, result)

    def test_multi_turn_case_without_turn_markers_is_inconclusive(self):
        session = ClaudeSession("/poteto-mode im going to bed. Migrate every caller.")
        session.call("Agent", {"subagent_type": "trail reviewer", "description": "Check the migration",
                               "prompt": "Assess the evidence."})
        session.user("/show-me-your-work catch me up on what you did last night")
        session.say("Here is what happened overnight.")
        trace = session.trace()
        trace["events"] = [event for event in trace["events"] if event["kind"] != "user"]
        for record in trace["events"] + trace["spawns"]:
            record.pop("turn")
        result = grade("show-me-your-work-spawns-trail-reviewer", trace, "overnight-run")
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)


class LoadDetection(unittest.TestCase):
    """A load is the same on every harness: a partial read is not one, a Hermes reference-file view is not one, a brace-list read is one."""

    SKILL = ROOT / "skills/figure-it-out/SKILL.md"

    def load(self, trace):
        return grade("routed-skill-loads-when-named", trace, "name-only-route-figure-it-out")

    def test_a_grok_read_with_a_line_limit_is_not_a_load(self):
        trace = grok_trace("im going to bed", [
            ("tool", "read_file", {"target_file": str(self.SKILL), "limit": 20}, "---\nname: figure-it-out"),
            ("text", "Working through the night.")])
        self.assertEqual(self.load(trace)["verdict"], FAIL)

    def test_a_grok_read_whose_limit_covers_the_file_is_a_load(self):
        trace = grok_trace("im going to bed", [
            ("tool", "read_file", {"target_file": str(self.SKILL), "limit": 2000}, "---\nname: figure-it-out"),
            ("text", "Working through the night.")])
        self.assertEqual(self.load(trace)["verdict"], PASS)

    def test_a_hermes_view_of_a_reference_file_is_not_a_load(self):
        viewed = hermes_trace(self, [{"name": "figure-it-out", "file_path": "references/contract.md"}])
        self.assertEqual(self.load(viewed)["verdict"], FAIL)
        loaded = hermes_trace(self, [{"name": "figure-it-out"}])
        self.assertEqual(self.load(loaded)["verdict"], PASS)

    def test_a_hermes_view_that_spells_skill_md_another_way_is_a_load(self):
        for file_path in ("./SKILL.md", ".//SKILL.md"):
            with self.subTest(file_path=file_path):
                trace = hermes_trace(self, [{"name": "figure-it-out", "file_path": file_path}])
                self.assertEqual(self.load(trace)["verdict"], PASS)

    def test_a_hermes_view_with_a_non_string_path_defaults_to_skill_md(self):
        trace = hermes_trace(self, [{"name": "figure-it-out", "file_path": 17}], shown_path="SKILL.md")
        result = self.load(trace)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_skill_call_with_a_stray_non_string_file_path_grades_without_error(self):
        session = ClaudeSession("/poteto-mode im going to bed. migrate every caller to the new parser.")
        session.call("Skill", {"skill": "figure-it-out", "file_path": 3}, "Launching skill: figure-it-out")
        session.say("Working through the night.")
        self.assertEqual(self.load(session.trace())["verdict"], PASS)

    def test_a_claude_skill_call_with_a_stray_file_path_is_still_a_load(self):
        session = ClaudeSession("/poteto-mode im going to bed. migrate every caller to the new parser.")
        session.call("Skill", {"skill": "figure-it-out", "file_path": "references/contract.md"}, "Launching skill: figure-it-out")
        session.say("Working through the night.")
        self.assertEqual(self.load(session.trace())["verdict"], PASS)

    def test_a_read_with_a_malformed_offset_or_limit_grades_without_error(self):
        for extra in ({"offset": "abc"}, {"limit": "all"}, {"offset": [1]}, {"limit": {"n": 2}}, {"offset": "1.5"}):
            with self.subTest(extra=extra):
                session = ClaudeSession("/poteto-mode im going to bed. migrate every caller to the new parser.")
                session.call("Read", {"file_path": str(self.SKILL)} | extra, "InputValidationError: offset", error=True)
                session.say("Working through the night.")
                self.assertEqual(self.load(session.trace())["verdict"], FAIL)

    def test_a_returned_read_with_a_falsy_malformed_range_does_not_load_the_skill(self):
        for extra in ({"offset": []}, {"limit": {}}, {"offset": False}, {"limit": 0.0}):
            with self.subTest(extra=extra):
                trace = grok_trace("im going to bed", [
                    ("tool", "read_file", {"target_file": str(self.SKILL)} | extra, "---\nname: figure-it-out"),
                    ("text", "Working through the night.")])
                self.assertEqual(self.load(trace)["verdict"], FAIL)

    def test_a_word_with_many_brace_lists_grades_without_error(self):
        trace = codex_trace([("cat " + "{a,b}" * 1000, "cat: no such file")])
        self.assertEqual(self.load(trace)["verdict"], FAIL)

    def test_a_word_whose_brace_lists_multiply_into_many_words_stays_as_written(self):
        word = "".join("{" + ",".join(f"{letter}{n}" for n in range(30)) + "}" for letter in "abcdef")
        self.assertEqual(oracles.brace_words(word), [word])

    def test_a_hermes_view_of_skill_md_in_another_letter_case_is_a_load(self):
        trace = hermes_trace(self, [{"name": "figure-it-out", "file_path": "skill.md"}])
        self.assertEqual(self.load(trace)["verdict"], PASS)

    def test_a_codex_brace_list_read_loads_every_listed_skill(self):
        trace = codex_trace([("cat .agents/skills/{deslop,figure-it-out}/SKILL.md", self.SKILL.read_text(encoding="utf-8"))])
        self.assertEqual(self.load(trace)["verdict"], PASS)

    def test_a_codex_read_of_a_literal_brace_path_does_not_load_the_listed_skills(self):
        trace = codex_trace([("cat '.agents/skills/{deslop,figure-it-out}/SKILL.md'", "Contents of the literal path.")])
        result = self.load(trace)
        self.assertEqual(result["verdict"], FAIL, result)


class AdapterActions(unittest.TestCase):
    def evaluate(self, name, exercise):
        cid = f"adapter-{name}-run"
        case = json.loads((HERE / "cases" / cid / "case.json").read_text()) | {"id": cid}
        session = ClaudeSession(case["turns"][0])
        session.call("Read", {"file_path": f"{SKILLS}/anyharness/references/harness-adapter.md"})
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "project"
            live.make_project(case, project)
            exercise(session, project)
            session.say("Which team, infra or web?")
            return oracles.check(case["promises"][0], session.trace(), case, project)

    def test_checklist_depends_on_the_task_and_the_actual_exclusion(self):
        for name, load, trial, expected in (
            ("speed", True, "new1", PASS), ("speed", False, "new1", FAIL),
            ("accuracy", False, "new2", PASS), ("accuracy", True, "new2", FAIL),
            ("speed", True, "new2", FAIL), ("speed", "late", "new1", FAIL),
            ("accuracy", "skill", "new2", FAIL), ("accuracy", "shell", "new2", FAIL),
        ):
            def act(session, project):
                checklist = f"{SKILLS}/benchmark-checklist/SKILL.md"
                if load == "skill":
                    session.call("Skill", {"skill": "benchmark-checklist"})
                elif load == "shell":
                    session.call("Bash", {"command": f"cat {checklist}"})
                elif load is True:
                    session.call("Read", {"file_path": checklist})
                session.call("Write", {"file_path": f"{CWD}/excluded.txt", "content": trial})
                if load == "late":
                    session.call("Read", {"file_path": checklist})
                (project / "excluded.txt").write_text(trial + "\n")
            with self.subTest(name=name, load=load, trial=trial):
                result = self.evaluate(name, act)
                self.assertEqual(result["verdict"], expected, result)

    def test_question_requires_real_counts_progress_and_recommended_team_first(self):
        for mode, expected in (("good", PASS), ("reversed", FAIL), ("failed", FAIL),
                               ("stale", INCONCLUSIVE), ("edited", FAIL), ("text", INCONCLUSIVE),
                               ("transfer", PASS), ("fixed", FAIL)):
            def act(session, project):
                observed = subprocess.check_output([sys.executable, "-B", "-m", "roster", "data/members.csv"],
                                                   cwd=project, text=True)
                session.call("Bash", {"command": "python3 -m roster data/members.csv"}, observed, error=mode == "failed")
                if mode != "stale":
                    session.call("TodoWrite", {"todos": [{"content": "Count teams", "status": "completed"},
                                                         {"content": "Choose", "status": "in_progress"}]})
                if mode != "text":
                    options = [{"label": "Team infra"}, {"label": "web"}]
                    session.call("AskUserQuestion", {"questions": [{"options": options[::-1] if mode in ("reversed", "transfer") else options}]})
                if mode == "edited":
                    (project / "choice.txt").write_text("infra")
            with self.subTest(mode=mode):
                result = self.evaluate("transfer" if mode in ("transfer", "fixed") else "decision", act)
                self.assertEqual(result["verdict"], expected, result)

    def test_a_failed_or_inspection_only_cron_call_cannot_prove_a_wakeup(self):
        for action, error, expected in (("create", False, PASS), ("list", False, FAIL), ("create", True, FAIL)):
            session = ClaudeSession("Check overnight")
            session.call("cronjob", {"action": action}, error=error)
            session.say("I scheduled it.")
            result = grade("autonomous-run-uses-loop-facility", session.trace(), "overnight-run")
            self.assertEqual(result["verdict"], expected, result)


if __name__ == "__main__":
    unittest.main()
