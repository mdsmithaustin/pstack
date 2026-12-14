import json
import re
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)


class SkillInvocationPolicy(unittest.TestCase):
    def test_invocation_flags_match_codex_policy(self):
        for path in SKILLS.glob("*/SKILL.md"):
            with self.subTest(skill=path.parent.name):
                fields = FRONTMATTER.match(path.read_text()).group(1)
                policy = path.parent / "agents/openai.yaml"
                gated = policy.exists() and bool(re.search(r"^\s+allow_implicit_invocation:\s*false\s*$", policy.read_text(), re.M))
                self.assertEqual(re.findall(r"^disable-model-invocation:\s*(.*)$", fields, re.M),
                                 ["true"] if gated else [])

    def test_trigger_inventory_names_every_skill(self):
        shipped = sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md"))
        triggers = json.loads(Path(__file__).with_name("skill-trigger-cases.json").read_text())["triggers"]
        self.assertEqual(sorted(case["skill"] for case in triggers), shipped)


if __name__ == "__main__":
    unittest.main()
