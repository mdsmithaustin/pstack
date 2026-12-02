"""Session fragments run through the real harness adapters, then graded by the real oracles."""
import json
import unittest
from pathlib import Path

import oracles
from harnesses import claude_code
from oracles import PASS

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

    def call(self, name, given, result="ok"):
        self.n += 1
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
            {"type": "tool_use", "id": f"t{self.n}", "name": name, "input": given}]}})
        self.rows.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{self.n}", "content": result}]}})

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


if __name__ == "__main__":
    unittest.main()
