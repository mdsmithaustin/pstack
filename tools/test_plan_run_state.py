import unittest
from pathlib import Path


MODE = Path(__file__).resolve().parents[1] / "skills/poteto-mode"
ENTRY = (MODE / "SKILL.md").read_text()


class RunState(unittest.TestCase):
    def test_gated_publish_precedes_review_or_commit(self):
        rule = next(line for line in ENTRY.splitlines() if "(references/gated-publish.md)" in line)
        for check in ("Before the first independent diff review or commit, whichever comes first",
                      "your brief says so", "`NO_MISTAKES_GATE`", "`.no-mistakes.yaml`", "`git remote get-url no-mistakes`",
                      "[gated publish](references/gated-publish.md)"):
            self.assertIn(check, rule)
        self.assertIn("[unattended runs](references/unattended.md)", ENTRY)
        self.assertIn("Write the budget in the first item", ENTRY)

    def test_the_run_state_says_what_to_do_when_the_worktree_cannot_be_made(self):
        self.assertIn("If `git worktree add` fails and the checkout holds no unrelated changes, branch off trunk there.", ENTRY)

    def test_bug_fix_loads_the_root_cause_principle(self):
        self.assertIn("When you debug, $principle-fix-root-causes.", ENTRY)
        self.assertIn("2. **Root-caused.**", (MODE / "playbooks/bug-fix.md").read_text())
