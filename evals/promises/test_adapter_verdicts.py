"""Session fragments run through the real harness adapters, then graded by the real oracles."""
import json
import unittest
from pathlib import Path

import oracles
from harnesses import claude_code
from oracles import FAIL, PASS

HERE = Path(__file__).resolve().parent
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


class TaskDescription(unittest.TestCase):
    """plan.py tells the lead to record the opening fields in the first item; a Claude Code task carries them in its description."""

    def test_opening_fields_in_the_task_description_identify_the_playbook(self):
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
        self.assertEqual(trace["worklist"][0]["items"][0]["text"].count("start commit: 0ab5a9d1c2e3"), 1)


class PlanScriptRoutes(unittest.TestCase):
    """A plan.py <stem> call that returned without error is a routing event, as the 2026-11-25 screen's filed rule defines one."""

    def routed(self, error):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        printed = "Traceback: no such playbook" if error else f"playbook: feature ({SKILLS}/poteto-mode/playbooks/feature.md)\nroute: standard"
        session.call("Bash", {"command": f"python3 {SKILLS}/poteto-mode/scripts/plan.py feature --harness claude-code"}, printed, error=error)
        session.call("Edit", {"file_path": f"{CWD}/tally/__main__.py", "old_string": "a", "new_string": "b"})
        session.say("Added the --json flag.")
        return grade("feature-prompt-routes-to-feature", session.trace(), "route-feature")

    def test_a_returned_plan_call_routes_to_its_playbook(self):
        result = self.routed(error=False)
        self.assertEqual(result["verdict"], PASS, result)

    def test_a_plan_call_that_errored_routes_nowhere(self):
        result = self.routed(error=True)
        self.assertEqual(result["verdict"], FAIL, result)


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


if __name__ == "__main__":
    unittest.main()
