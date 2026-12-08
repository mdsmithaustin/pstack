import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/pstack-harness/scripts/subagents.py"


def clauses(*args):
    done = subprocess.run([sys.executable, str(SCRIPT), "clauses", *args], capture_output=True, text=True)
    return done.returncode, done.stdout


class BriefClauses(unittest.TestCase):
    def test_committing_brief_carries_every_required_clause(self):
        code, text = clauses("--source", "/work/task.md", "--start-commit", "abc123", "--branch", "feat/x")
        self.assertEqual(code, 0)
        self.assertIn("Read the original task in full before any work: /work/task.md.", text)
        self.assertIn("each marked quoted, current behavior, or inferred.", text)
        self.assertIn("Build what you can trace to the source or to the file a mark names.", text)
        self.assertIn("Report what you cannot trace with the work. Stop without building only when it decides what to build.", text)
        self.assertIn("This run is attended.", text)
        self.assertIn("Commit on branch feat/x, off trunk", text)
        self.assertIn("credential files such as `.env`", text)
        self.assertIn(f"`python3 {shlex.quote(str(SCRIPT.with_name('preserve.py')))} --since abc123`, with `--rows <the rows file>` added", text)
        self.assertIn("add the quoted reason line it asks for to that rows file.", text)
        self.assertNotIn("PSTACK_SKILLS_ROOT", text)
        self.assertIn(f"Complete deslop's Before each commit check, in `{SCRIPT.parents[2] / 'deslop/SKILL.md'}`, before every commit", text)
        self.assertIn("before every commit or amend", text)
        self.assertIn("nested delegates, replacement owners, and fix rounds", text)

    def test_read_rule_comes_before_the_first_read_it_governs(self):
        for arguments in (("--source", "t.md"), ("--source", "t.md", "--no-commits")):
            with self.subTest(arguments=arguments):
                text = clauses(*arguments)[1]
                self.assertTrue(text.startswith("- A cut-off read is no read. "), text)
                self.assertTrue(text.splitlines()[1].startswith("- On Codex, read one file per call"), text)

    def test_every_brief_points_at_worker_rules_before_the_source(self):
        worker = SCRIPT.parents[2] / "poteto-mode/worker.md"
        self.assertTrue(worker.is_file())
        for arguments in (("--source", "t.md"), ("--source", "t.md", "--no-commits")):
            with self.subTest(arguments=arguments):
                text = clauses(*arguments)[1]
                pointer = f"- Read `{worker}` before anything else."
                self.assertIn(pointer, text)
                self.assertLess(text.index("On Codex, read one file per call"), text.index(pointer))
                self.assertLess(text.index(pointer), text.index("Read the original task in full"))

    def test_cleanup_cadence_follows_the_run(self):
        self.assertIn("before each push, over every commit not yet pushed", clauses("--source", "t.md", "--cleanup", "push")[1])

    def test_unattended_state_reaches_the_brief(self):
        self.assertIn("This run is unattended. Do not wait for a human reply.", clauses("--source", "t.md", "--unattended")[1])

    def test_no_commits_brief_drops_commit_clauses(self):
        text = clauses("--source", "t.md", "--no-commits")[1]
        self.assertIn("Do not commit. Return the uncommitted diff", text)
        self.assertNotIn("preserve.py", text)

    def test_project_without_a_repository_names_no_branch(self):
        self.assertIn("no repository trunk yet", clauses("--source", "t.md")[1])

    def test_a_start_commit_with_a_space_stays_one_argument(self):
        text = clauses("--source", "t.md", "--start-commit", "no commits")[1]
        self.assertIn(f"{shlex.quote(str(SCRIPT.with_name('preserve.py')))} --since 'no commits'`", text)

    def test_a_bug_fix_delegate_lands_the_reproducer_first(self):
        text = clauses("--source", "t.md", "--failing-test-first")[1]
        self.assertIn("Land the failing reproducer in its own commit before the fix", text)
        self.assertNotIn("Commit the tests with the code that passes them.", text)
        self.assertIn("Commit the tests with the code that passes them.", clauses("--source", "t.md")[1])

    def test_a_builder_brief_reads_the_spec_rows_page_and_names_its_rows_file(self):
        page = SCRIPT.parents[2] / "poteto-mode/references/spec-rows.md"
        text = clauses("--source", "t.md", "--start-commit", "abc123", "--rows", "/work/.audit/x/spec-rows.tsv")[1]
        self.assertIn(f"Read `{page}` in full before any code or test, then build from the rows file "
                      "`/work/.audit/x/spec-rows.tsv` as its Build from rows section says.", text)
        self.assertIn(f"{shlex.quote(str(SCRIPT.with_name('preserve.py')))} --since abc123 --rows /work/.audit/x/spec-rows.tsv`, then", text)
        self.assertLess(text.index("Read the original task in full"), text.index(f"Read `{page}`"))

    def test_a_review_brief_reads_the_spec_rows_page_and_names_no_rows_file(self):
        page = SCRIPT.parents[2] / "poteto-mode/references/spec-rows.md"
        text = clauses("--source", "t.md", "--no-commits", "--rows-review")[1]
        self.assertIn(f"Read `{page}` in full before any other work, then review as its Review from rows section says. "
                      "Open no rows file but your own.", text)
        self.assertNotIn("spec-rows.tsv", text)
        self.assertNotIn("spec-rows.md", clauses("--source", "t.md")[1])
        self.assertEqual(clauses("--source", "t.md", "--rows", "r.tsv", "--rows-review")[0], 2)

    def test_every_section_a_clause_names_exists_in_the_page(self):
        page = (SCRIPT.parents[2] / "poteto-mode/references/spec-rows.md").read_text(encoding="utf-8")
        for section in ("Build from rows", "Review from rows"):
            self.assertIn(f"\n## {section}\n", page)

    def test_source_is_required(self):
        self.assertEqual(clauses()[0], 2)

    def test_every_documented_clauses_command_runs_as_written(self):
        skills = SCRIPT.parents[2]
        documented = [
            (path, span)
            for path in sorted(skills.rglob("*.md"))
            for span in re.findall(r"`([^`]*subagents\.py\"? clauses[^`]*)`", path.read_text(encoding="utf-8"))
        ]
        self.assertGreaterEqual(len(documented), 2)
        with tempfile.NamedTemporaryFile(suffix=".md") as source:
            for path, span in documented:
                with self.subTest(file=str(path.relative_to(skills)), command=span):
                    arguments = re.sub(r"<[^>]+>", source.name, span.split(" clauses", 1)[1])
                    code, _ = clauses(*shlex.split(arguments))
                    self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
