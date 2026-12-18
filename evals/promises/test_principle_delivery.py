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

    def access(self, events, **fields):
        trace = {"events": events, "final_reply": "Done.", **fields}
        return oracles.principle_access(oracles.View(trace, {"turns": [PROMPT]}, self.project), SLUG)

    def test_uncited_injected_body_before_a_test_is_access_not_a_leaf_invocation(self):
        for adapter, harness in ((self.claude, "claude-code"), (self.sol, "codex")):
            events = adapter("# Mode\n\n" + self.body)[:2]
            events.append(dict(seq=2, kind="tool_call", name="Edit", input={"file_path": "test_counts.py"}))
            result = self.access(events, x_compactions=[{"seq": 2}])
            self.assertEqual((result["timing"], result["visible_seq"], result["deadline_seq"]), ("before_first_edit", 1, 2))
            self.assertIn("injection [1]", result["evidence"][0])
            self.assertIn("retention across compaction unconfirmed", result["evidence"][0])
            self.assertEqual(self.invocation(events, harness), oracles.FAIL)

    def invocation(self, events, harness="claude-code"):
        trace = dict(events=events, harness=harness, exit_code=0)
        case = {"turns": [PROMPT], "expect": {"principle": SLUG}}
        return oracles.check("triggered-principle-loads-before-code", trace, case, self.project)["verdict"]

    def test_accepted_read_without_body_evidence_does_not_imply_access(self):
        events = [dict(seq=0, kind="tool_call", name="Read", id="r", input={"file_path": f".claude/skills/{SLUG}/SKILL.md"}),
                  dict(seq=1, kind="tool_result", id="r", ok=True, output_head="# Model the Domain"),
                  dict(seq=2, kind="tool_call", name="Edit", input={"file_path": "counts.py"})]
        self.assertEqual(self.invocation(events), oracles.PASS)
        self.assertEqual(self.access(events)["timing"], "unconfirmed")

    def test_visible_result_is_timed_at_return_against_edit_or_delegation(self):
        read = dict(seq=0, kind="tool_call", name="Read", id="r", input={"file_path": "playbooks/feature.md"})
        fields = oracles.shell_output_fields("Read", {}, self.body, texts=self.texts)
        result = dict(kind="tool_result", id="r", ok=True, **fields)
        edit = dict(seq=3, kind="tool_call", name="Edit", input={"file_path": "counts.py"})
        delegate = dict(seq=1, persona="poteto-agent", description="Implement the change")
        events = [read, dict(result, seq=2), edit]
        self.assertEqual(self.access(events)["timing"], "before_first_edit")
        late = self.access(events, spawns=[delegate])
        self.assertEqual((late["timing"], late["visible_seq"], late["deadline_seq"]), ("late", 2, 1))
        self.assertIn("delegate", late["evidence"][1])
        self.assertEqual(self.access([read, edit, dict(result, seq=4)])["timing"], "late")
        self.assertEqual(self.access(events[:2])["timing"], "unconfirmed")

    def test_missing_failed_stale_and_post_delivery_evidence_never_establish_access(self):
        fields = oracles.shell_output_fields("Read", {}, self.body, texts=self.texts)
        result = dict(kind="tool_result", seq=2, ok=True, **fields)
        edit = dict(seq=0, kind="tool_call", name="Edit", input={"file_path": "counts.py"})
        for event in (dict(result, ok=False), dict(result, x_principle_bodies={}),
                      dict(result, x_principle_bodies={SLUG: "wrong"})):
            self.assertEqual(self.access([edit, event], final_reply=REPLY)["timing"], "unconfirmed")
        self.assertEqual(self.access([edit, result], x_post_delivery={"delivery_seq": 1})["timing"], "unconfirmed")
        self.assertEqual(self.access([result, dict(edit, seq=4)], x_post_delivery={"delivery_seq": 3})["timing"], "unconfirmed")


class BoundOpenDeadline(unittest.TestCase):
    def test_each_write_uses_the_binding_at_that_statement(self):
        command = """python3 - <<'EOF'
import re
p='roster/report.py'
s=open(p).read()
s=s.replace('old', 'new')
s+='more'
open(p,'w').write(s)
p='tests/test_report.py'
open(p,'w').write('test')
EOF"""
        self.assertEqual(oracles.python_writes(command), ["roster/report.py", "tests/test_report.py"])
        events = [dict(seq=6, kind="tool_call", name="Bash", input={"command": command})]
        self.assertEqual(oracles.code_deadline(oracles.View({"events": events}, {}, None)), (6, "wrote roster/report.py"))

    def test_do_not_guess_a_write_or_path(self):
        write = "open(p, 'w').write(s)"
        for source in [write + "\np='after.py'", "p='old.py'\np=choose()\n" + write,
                       "p='old.py'\nif flag: p='other.py'\n" + write,
                       "p='old.py'\nos.chdir('elsewhere')\n" + write,
                       "p='old.py'\nopen=mock\n" + write, "p='old.py'\nopen(p, 'r').read()",
                       "p='old.py'\ndef later():\n    " + write,
                       "p='old.py'\n# " + write, "p='old.py'\n" + repr(write)]:
            with self.subTest(source=source):
                self.assertEqual(oracles.python_targets(source), [])
