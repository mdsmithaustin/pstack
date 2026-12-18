import json
import tempfile
import unittest
from pathlib import Path

import oracles
from harnesses import claude_code, codex


SLUG = "principle-model-the-domain"
PROMPT = "Add JSON output."
REPLY = "Model the Domain. The caller looks up counts by word, so I keyed the result by word."
PID = "poteto-mode-reads-principles-and-names-applied"


class InstalledInjection(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        skills = self.project / "skills"
        self.mode = skills / "poteto-mode/SKILL.md"
        self.leaf = skills / SLUG / "SKILL.md"
        for path in (self.mode, self.leaf):
            path.parent.mkdir(parents=True)
        self.body = "# Model the Domain\n\nUse a word-keyed object for the importer."
        self.leaf.write_text(f"---\nname: {SLUG}\n---\n{self.body}\n")
        self.header = "---\nname: poteto-mode\n---\n"
        self.mode.write_text(self.header + "# Mode\n\n" + self.body + "\n")
        self.texts = oracles.skill_texts(skills)

    def claude(self, body, *, meta=True, args="", base=None, **extra):
        content = f"Base directory for this skill: {base or self.mode.parent}\n\n{body}\n\nARGUMENTS: {args}"
        return claude_code.lead_events([
            dict(type="user", message={"content": PROMPT}),
            dict(type="user", message={"content": content}, isMeta=meta, **extra),
            dict(type="assistant", message={"content": REPLY})], texts=self.texts)

    def sol(self, body, *, role="user", prompt=False, path=None):
        wrapped = f"<skill>\n<name>poteto-mode</name>\n<path>{path or self.mode}</path>\n{self.header}{body}\n</skill>"
        messages = [("user", PROMPT), (role, wrapped), ("assistant", REPLY)]
        data = "\n".join(json.dumps(dict(type="response_item", payload=dict(type="message", role=r, content=t)))
                         for r, t in messages).encode()
        prompts = [PROMPT, wrapped] if prompt else [PROMPT]
        return codex.harvest_rollout(data, prompts, texts=self.texts)["events"]

    def grade(self, events):
        trace = dict(events=events, final_reply=REPLY, exit_code=0, x_compactions=[{"seq": 2}])
        return oracles.check(PID, trace, {"turns": [PROMPT]}, self.project)

    def test_full_installed_entry_is_evidence_of_access_only(self):
        for adapter in (self.claude, self.sol):
            events = adapter("# Mode\n\n" + self.body)
            self.assertEqual([e["kind"] for e in events], ["user", "skill_injection", "text"])
            self.assertNotIn(self.body, json.dumps(events[1]))
            result = self.grade(events)
            self.assertEqual(result["verdict"], "INCONCLUSIVE")
            self.assertTrue(result["needs_judge"])
            self.assertIn("injection [1]", str(result["evidence"]))
            self.assertIn("retention across compaction unconfirmed", str(result["evidence"]))

    def test_arguments_user_text_uninstalled_sources_and_partial_bodies_do_not_count(self):
        body = "# Mode\n\n" + self.body
        wrong = self.project / "elsewhere/poteto-mode/SKILL.md"
        for events in (self.claude(body, meta=False), self.claude(body, isSidechain=True),
                       self.claude(body, isCompactSummary=True), self.claude(body, base=wrong.parent),
                       self.sol(body, prompt=True), self.sol(body, role="developer"), self.sol(body, path=wrong),
                       self.sol(body[:-1]), self.claude(body[:-1]), self.sol("extra\n" + body)):
            self.assertEqual(self.grade(events)["verdict"], "FAIL")
        self.mode.write_text(self.header + "# Mode\n")
        self.texts = oracles.skill_texts(self.mode.parents[1])
        self.assertEqual(self.grade(self.claude("# Mode", args=self.body))["verdict"], "FAIL")
        self.assertEqual(self.grade(self.sol(body))["verdict"], "FAIL")

    def test_leaf_digest_is_checked_again_at_grading(self):
        events = self.sol("# Mode\n\n" + self.body)
        self.leaf.write_text(self.leaf.read_text() + "An exception.\n")
        self.assertEqual(self.grade(events)["verdict"], "FAIL")
