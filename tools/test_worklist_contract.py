import unittest
from pathlib import Path


SKILLS = Path(__file__).resolve().parents[1] / "skills"


class WorklistContract(unittest.TestCase):
    def test_callers_use_declared_states(self):
        adapter = (SKILLS / "anyharness/references/harness-adapter.md").read_text()
        contract = next(line for line in adapter.splitlines() if line.startswith("- `%worklist`"))
        self.assertIn("ordered list in your session's task, todo or plan tool", contract)
        self.assertIn("Update it on each change, with one item active.", contract)
        self.assertIn("Complete a skipped item with `skipped: <reason>` in its text.", contract)
        self.assertIn("Only with no such tool, post a numbered list in your reply.", contract)
        entry = (SKILLS / "poteto-mode/SKILL.md").read_text()
        self.assertIn("create a %worklist from it:", entry)
        self.assertIn("Then one item per numbered step, in order", entry)
        self.assertIn("Mark an item `completed` only when its step's outcome holds, with the evidence in the item.", entry)
        feature = (SKILLS / "poteto-mode/playbooks/feature.md").read_text()
        self.assertIn("record `no existing code` as the outcome and keep the step `completed`", feature)


if __name__ == "__main__":
    unittest.main()
