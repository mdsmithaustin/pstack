import re
import unittest
from pathlib import Path


MODE = Path(__file__).resolve().parents[1] / "skills/poteto-mode"


class PlaybookInstructions(unittest.TestCase):
    def test_the_endpoint_reference_owns_the_commit_rule_for_a_skipped_pr(self):
        endpoint = (MODE / "references/endpoint.md").read_text(encoding="utf-8")
        self.assertIn("A skipped push or PR never skips that step's commits.", endpoint)

    def test_a_sandbox_alone_is_not_a_gated_repository(self):
        text = (MODE / "playbooks/opening-a-pr.md").read_text(encoding="utf-8")
        self.assertIn("`SANDBOX_NAME` alone does not make a repository gated.", text)
        entry = (MODE / "SKILL.md").read_text()
        gate = next(line for line in entry.splitlines() if "(references/gated-publish.md)" in line)
        self.assertNotIn("SANDBOX_NAME", gate)

    def test_no_playbook_or_reference_names_a_route(self):
        words = re.compile(r"risk facts|lightweight|intensive route|standard route|--route|routes\.md|raise the route")
        for path in sorted((MODE / "playbooks").glob("*.md")) + sorted((MODE / "references").glob("*.md")) + [MODE / "SKILL.md"]:
            with self.subTest(path=path.name):
                self.assertIsNone(words.search(path.read_text(encoding="utf-8")))

    def test_entry_lists_every_playbook_and_the_nested_pr_procedure(self):
        text = (MODE / "SKILL.md").read_text()
        listed = set(re.findall(r"\(playbooks/([a-z-]+)\.md\)", text))
        self.assertIn("Opening a PR", text)
        self.assertEqual(listed | {"opening-a-pr"}, {path.stem for path in (MODE / "playbooks").glob("*.md")})

    def test_every_outcome_first_step_opens_with_a_bold_outcome_and_a_sentence(self):
        for name in ("feature", "bug-fix", "refactoring", "investigation", "research", "code-review",
                     "prototype", "perf-issue", "hillclimb", "runtime-forensics", "trace-forensics"):
            steps = [line for line in (MODE / "playbooks" / f"{name}.md").read_text().splitlines() if re.match(r"\d+\. ", line)]
            self.assertTrue(steps, name)
            for line in steps:
                self.assertRegex(line, r"^\d+\. \*\*[A-Z][^*`(]*\.\*\* \S", f"{name}: {line[:60]}")

    def test_step_titles_name_outcomes_not_skills(self):
        for name in ("feature", "bug-fix", "refactoring", "perf-issue"):
            for line in (MODE / "playbooks" / f"{name}.md").read_text(encoding="utf-8").split("\n"):
                title = re.match(r"\d+\. \*\*([^*]+)\*\*", line)
                if title:
                    self.assertNotIn("`", title.group(1), f"{name}: {title.group(1)}")
                    self.assertNotIn("(", title.group(1), f"{name}: {title.group(1)}")

if __name__ == "__main__":
    unittest.main()
