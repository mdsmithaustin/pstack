import json
import tempfile
import unittest
import uuid
from pathlib import Path

import live
import oracles
from harnesses import claude_code, codex


def message(role, content):
    return {"type": role, "message": {"role": role, "content": content}}


def jsonl(rows):
    return "\n".join(map(json.dumps, rows)).encode()


class PostDelivery(unittest.TestCase):
    def setUp(self):
        self.session = str(uuid.uuid4())
        self.prior = "I changed the export. Both modes passed."
        self.final = "The timer fired. The work was already delivered."
        self.rows = [message("user", "Fix it"), message("assistant", "Earlier commentary"),
                     message("assistant", self.prior), dict(message("user", "Timer"), isMeta=True),
                     message("assistant", self.final)]
        self.stream = [{"type": "result", "subtype": "success", "result": self.prior},
                       {"type": "command_lifecycle", "state": "started", "command_uuid": "timer", "wakeup_source": "loop_wakeup"},
                       {"type": "result", "subtype": "success", "result": self.final},
                       {"type": "command_lifecycle", "state": "completed", "command_uuid": "timer"}]
        for event in self.stream:
            event["session_id"] = self.session

    def harvest(self, texts=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            case = {"id": "x", "fixture": "tally", "entry": "poteto-mode", "turns": ["Fix it"]}
            run = live.Run(root, "claude-code", case, "0" * 40, 60)
            run.project.mkdir(parents=True)
            run.skill_texts = texts or {}
            transcripts = root / "transcripts" / "slug"
            transcripts.mkdir(parents=True)
            (transcripts / f"{self.session}.jsonl").write_bytes(jsonl(self.rows))
            stream = root / "stream-0.jsonl"
            stream.write_bytes(jsonl(self.stream))
            run.turns = [dict(session_id=self.session, stream=str(stream), argv=["claude"],
                              exit_code=0, timed_out=False, duration_s=1)]
            return claude_code.harvest(run)

    def test_completed_timer_keeps_both_replies_and_followup_activity(self):
        self.rows[-1:-1] = [message("assistant", [{"type": "tool_use", "id": "r", "name": "Bash", "input": {"command": "pwd"}}]),
                            message("user", [{"type": "tool_result", "tool_use_id": "r", "content": "."}])]
        trace = self.harvest()
        self.assertEqual(trace["final_reply"], self.final)
        self.assertEqual(trace["x_delivery_reply"], self.prior)
        self.assertEqual(trace["x_post_delivery"], {"source": "loop_wakeup", "delivery_seq": 2,
                                                    "reply_seq": 5, "requires_review": True})

    def test_timer_commentary_must_match_the_entire_stream_suffix(self):
        note = message("assistant", "I will check again.")
        self.rows.insert(-1, note)
        self.stream[2:2] = [dict(e, session_id=self.session) for e in (note, self.rows[-1])]
        self.assertEqual(self.harvest()["x_delivery_reply"], self.prior)
        self.rows[-2] = message("assistant", "Unrelated message")
        self.assertNotIn("x_delivery_reply", self.harvest())

    def test_injection_worklist_and_delivery_use_one_event_sequence(self):
        base = "/w/.claude/skills/poteto-mode"
        body = "# Model the Domain\n\nKeep both formats together."
        texts = {base + "/SKILL.md": "---\nname: poteto-mode\n---\n" + body, "principle-model-the-domain": body}
        self.rows[1:1] = [
            dict(message("user", f"Base directory for this skill: {base}\n\n{body}"), isMeta=True),
            message("assistant", [{"type": "tool_use", "id": "a", "name": "TaskCreate", "input": {"subject": "Build"}}]),
        ]
        trace = self.harvest(texts)
        event = trace["events"][trace["worklist"][0]["seq"]]
        self.assertEqual(event["name"], "TaskCreate")
        self.assertEqual(trace["events"][trace["x_post_delivery"]["delivery_seq"]]["text"], self.prior)

    def test_retraction_remains_final_and_requires_review(self):
        correction = "I withdraw the report. The export still drops the last order."
        self.rows[-1] = message("assistant", correction)
        self.stream[-2]["result"] = correction
        trace = self.harvest()
        self.assertEqual(trace["final_reply"], correction)
        self.assertTrue(trace["x_post_delivery"]["requires_review"])

    def test_attribution_reviews_both_replies_and_excludes_reads_after_delivery(self):
        self.prior = "Model the Domain. I chose a table for the transitions."
        self.final = "I withdraw that claim. The code still uses flags."
        self.rows[2] = message("assistant", self.prior)
        self.rows[-1] = message("assistant", self.final)
        self.stream[0]["result"] = self.prior
        self.stream[-2]["result"] = self.final
        read = [message("assistant", [{"type": "tool_use", "id": "a", "name": "Read",
                                       "input": {"file_path": "/w/skills/principle-model-the-domain/SKILL.md"}}]),
                message("user", [{"type": "tool_result", "tool_use_id": "a", "content": "read"}])]
        self.rows[-1:-1] = read
        pid = "poteto-mode-reads-principles-and-names-applied"
        late = oracles.check(pid, self.harvest(), {}, None)
        self.assertEqual(late["verdict"], "INCONCLUSIVE")
        self.assertIn("access before delivery unconfirmed", str(late["evidence"]))
        self.assertNotIn("whole read requested", str(late["evidence"]))
        del self.rows[-3:-1]
        self.rows[2:2] = read
        result = oracles.check(pid, self.harvest(), {}, None)
        self.assertEqual(result["verdict"], "INCONCLUSIVE")
        self.assertTrue(result["needs_judge"])
        self.assertIn(self.prior, result["excerpt"])
        self.assertIn(self.final, result["excerpt"])

    def test_no_timer_text_or_earlier_better_reply_can_supply_the_boundary(self):
        self.stream = self.stream[::2]
        self.assertNotIn("x_delivery_reply", self.harvest())

    def test_intervening_user_or_ambiguous_boundaries_keep_only_the_final(self):
        events = claude_code.lead_events(self.rows)
        for idx, change in [(0, {"result": "Earlier commentary"}), (0, {"is_error": True}),
                            (1, {"wakeup_source": "other"}), (2, {"session_id": "other"}),
                            (2, {"subtype": "error"}), (3, {"command_uuid": "other"})]:
            stream = self.stream.copy()
            stream[idx] = {**stream[idx], **change}
            self.assertFalse(claude_code.delivery_fields(stream, events, self.session, 0), change)
        for stream in [self.stream[:-1], self.stream * 2, self.stream + self.stream[2:3],
                       self.stream[:2] + [dict(message("user", "New request"), session_id=self.session)] + self.stream[2:]]:
            self.assertFalse(claude_code.delivery_fields(stream, events, self.session, 0))
        self.rows.insert(-1, message("user", "Check again"))
        self.assertNotIn("x_delivery_reply", self.harvest())

    def test_codex_user_text_is_not_a_native_notification(self):
        rows = [{"type": "response_item", "payload": {"type": "message", "role": role, "content": text}}
                for role, text in [("assistant", self.prior), ("user", "<task-notification>Recheck</task-notification>"),
                                   ("assistant", self.final)]]
        lead = codex.harvest_rollout(jsonl(rows))
        self.assertEqual(lead["final_reply"], self.final)
        self.assertNotIn("x_delivery_reply", lead)
