import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/poteto-mode/scripts/subagents.py"


def clauses(*args):
    done = subprocess.run([sys.executable, str(SCRIPT), "clauses", *args], capture_output=True, text=True)
    return done.returncode, done.stdout


class BriefClauses(unittest.TestCase):
    def test_committing_brief_carries_every_required_clause(self):
        code, text = clauses("--source", "/work/task.md", "--branch", "feat/x")
        self.assertEqual(code, 0)
        self.assertIn("Read the original task in full before any work: /work/task.md.", text)
        self.assertIn("each marked quoted, current behavior, or inferred.", text)
        self.assertIn("Build what you can trace to the source or to the file a mark names.", text)
        self.assertIn("Report what you cannot trace with the work. Stop without building only when it decides what to build.", text)
        self.assertIn("This run is attended.", text)
        self.assertIn("Commit on branch feat/x, off trunk", text)
        self.assertIn("credential files such as `.env`", text)
        self.assertNotIn("PSTACK_SKILLS_ROOT", text)
        self.assertIn("Before every commit, run the project's own test command and return its output for each commit.", text)
        self.assertIn(f"Run $deslop, in `{SCRIPT.parents[2] / 'deslop/SKILL.md'}`, once on your whole diff, when your unit is built and before you report, and return its report.", text)
        self.assertIn("nested delegates, replacement owners, and fix rounds", text)

    def test_read_rule_comes_before_the_first_read_it_governs(self):
        for arguments in (("--source", "t.md"), ("--source", "t.md", "--no-commits")):
            with self.subTest(arguments=arguments):
                text = clauses(*arguments)[1]
                self.assertTrue(text.startswith("- A cut-off read is no read. "), text)
                self.assertIn("leaves the file or diff unread. Read the missing part before you act.", text.splitlines()[0])

    def test_every_brief_points_at_worker_rules_before_the_source(self):
        worker = SCRIPT.parents[2] / "poteto-mode/worker.md"
        self.assertTrue(worker.is_file())
        for arguments in (("--source", "t.md"), ("--source", "t.md", "--no-commits")):
            with self.subTest(arguments=arguments):
                text = clauses(*arguments)[1]
                pointer = f"- Read `{worker}` before starting the task."
                self.assertEqual(text.count(pointer), 1)
                self.assertNotIn("before anything else", text)
                self.assertLess(text.index("Read the missing part before you act."), text.index(pointer))
                self.assertLess(text.index(pointer), text.index("Read the original task in full"))

    def test_cleanup_cadence_follows_the_run(self):
        self.assertIn(f"Run $deslop, in `{SCRIPT.parents[2] / 'deslop/SKILL.md'}`, before each push, over every commit not yet pushed, and return its report.",
                      clauses("--source", "t.md", "--cleanup", "push")[1])

    def test_unattended_state_reaches_the_brief(self):
        self.assertIn("This run is unattended. Do not wait for a human reply.", clauses("--source", "t.md", "--unattended")[1])

    def test_no_commits_brief_drops_commit_clauses(self):
        text = clauses("--source", "t.md", "--no-commits")[1]
        self.assertIn("Do not commit. Return the uncommitted diff", text)
        self.assertNotIn("preserve.py", text)

    def test_read_only_brief_scopes_files_and_requires_cited_findings(self):
        code, text = clauses("--source", "t.md", "--read-only")
        self.assertEqual(code, 0)
        self.assertIn("Otherwise write only the named report in the project", text)
        self.assertIn("put any other files you create in a temp folder outside it.", text)
        self.assertIn("Quote the text you rely on with its file and line.", text)
        self.assertIn("Mark anything you did not open or run as unverified.", text)
        self.assertIn("When the brief names a report file, return its path and a one-line answer.", text)

    def test_read_only_brief_can_use_a_quoted_task_and_reply_without_files(self):
        code, text = clauses("--read-only")
        self.assertEqual(code, 0)
        self.assertIn("Read the original task quoted in this brief in full before any work.", text)
        self.assertIn("each marked quoted, current behavior, or inferred.", text)
        self.assertIn("If the brief names no report file, create or change no files.", text)
        self.assertTrue(text.endswith("Otherwise return your findings and evidence in a message.\n"))
        self.assertNotIn("None", text)

    def test_read_only_brief_keeps_the_task_and_run_state_without_build_instructions(self):
        code, text = clauses("--source", "t.md", "--read-only", "--unattended")
        self.assertEqual(code, 0)
        self.assertIn("Read the original task in full before any work: t.md.", text)
        self.assertIn("This run is unattended.", text)
        self.assertNotRegex(text, r"(?i)build|commit|deslop|push a branch|what changed")

    def test_project_without_a_repository_names_no_branch(self):
        self.assertIn("no repository trunk yet", clauses("--source", "t.md")[1])

    def test_a_bug_fix_delegate_lands_the_reproducer_first(self):
        text = clauses("--source", "t.md", "--failing-test-first")[1]
        self.assertIn("Land the failing reproducer in its own commit before the fix", text)
        self.assertNotIn("Commit the tests with the code that passes them.", text)
        self.assertIn("Commit the tests with the code that passes them.", clauses("--source", "t.md")[1])

    def test_a_builder_brief_reads_the_spec_rows_page_and_names_its_rows_file(self):
        page = SCRIPT.parents[2] / "poteto-mode/references/spec-rows.md"
        text = clauses("--source", "t.md", "--rows", "/work/.audit/x/spec-rows.tsv")[1]
        self.assertIn(f"Read `{page}` in full before any code or test, then build from the rows file "
                      "`/work/.audit/x/spec-rows.tsv` as its Build from rows section says.", text)
        self.assertLess(text.index("Read the original task in full"), text.index(f"Read `{page}`"))

    def test_a_review_brief_reads_the_spec_rows_page_and_names_no_rows_file(self):
        page = SCRIPT.parents[2] / "poteto-mode/references/spec-rows.md"
        text = clauses("--source", "t.md", "--no-commits", "--rows-review")[1]
        self.assertIn(f"Read `{page}` in full before any other work, then write your rows as its Second reading section says. "
                      "Open no rows file but your own.", text)
        self.assertNotIn("spec-rows.tsv", text)
        self.assertNotIn("spec-rows.md", clauses("--source", "t.md")[1])
        self.assertEqual(clauses("--source", "t.md", "--rows", "r.tsv", "--rows-review")[0], 2)

    def test_every_section_a_clause_names_exists_in_the_page(self):
        page = (SCRIPT.parents[2] / "poteto-mode/references/spec-rows.md").read_text(encoding="utf-8")
        for section in ("Build from rows", "Second reading"):
            self.assertIn(f"\n## {section}\n", page)

    def test_source_is_required_except_for_read_only_briefs(self):
        for args in ((), ("--no-commits",), ("--rows", "r.tsv"), ("--rows-review",)):
            with self.subTest(args=args):
                self.assertEqual(clauses(*args)[0], 2)

    def test_every_documented_clauses_command_runs_as_written(self):
        skills = SCRIPT.parents[2]
        documented = [
            (path, span)
            for path in sorted(skills.rglob("*.md"))
            for span in re.findall(r'(?m)^\s*(python3 "[^"\n]*subagents\.py" clauses .+)$', path.read_text(encoding="utf-8"))
        ]
        self.assertIn((skills / "poteto-mode/references/delegation.md",
                       'python3 "<installed skills root>/poteto-mode/scripts/subagents.py" clauses --source <file>'), documented)
        with tempfile.NamedTemporaryFile(suffix=".md") as source:
            for path, span in documented:
                with self.subTest(file=str(path.relative_to(skills)), command=span):
                    arguments = re.sub(r"<[^>]+>", source.name, span.split(" clauses", 1)[1])
                    code, _ = clauses(*shlex.split(arguments))
                    self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
