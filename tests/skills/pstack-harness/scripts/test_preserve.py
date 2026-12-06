import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "skills/pstack-harness/scripts/preserve.py"
ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": ""}
FIRST = """## specs/one.md

- id: A1
  quote: "Print the sum of the arguments."
  input: `add 2 3`
  expect: `5`
- id: A2
  quote: "Zero-indent layout."
  expect: GAP: one line, or one line per key?
"""


class Preserve(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write(".pstack/spec-rows.md", FIRST)
        self.write("tests/test_add.py", "assert 2 + 3 == 5  # A1\n")
        self.write("add.py", "print(5)\n")
        self.start = self.commit("first task")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def append(self, name, text):
        self.write(name, (self.repo / name).read_text(encoding="utf-8") + text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def preserve(self, since=None, cwd=None):
        return subprocess.run([sys.executable, str(SCRIPT), "--since", since or self.start], cwd=cwd or self.repo,
                              env=ENV, capture_output=True, text=True)

    def assert_lists(self, done, *needles):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for needle in needles:
            self.assertIn(needle, done.stdout)

    def test_an_unchanged_project_has_nothing_to_resolve(self):
        self.write("add.py", "print(2 + 3)\n")
        done = self.preserve()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("0 to resolve", done.stdout)
        self.assertIn("this script ran none", done.stdout)

    def test_a_changed_row_needs_a_superseding_row(self):
        self.write(".pstack/spec-rows.md", FIRST.replace("expect: `5`", "expect: `5.0`"))
        self.assert_lists(self.preserve(), "row A1 changed", "supersedes: A1")
        self.append(".pstack/spec-rows.md", '\n## specs/two.md\n\n- id: B1\n  supersedes: A1\n'
                    '  quote: "Print the sum as a decimal."\n  input: `add 2 3`\n  expect: `5.0`\n')
        self.assertEqual(self.preserve().returncode, 0)

    def test_whitespace_inside_a_row_is_not_a_change(self):
        self.write(".pstack/spec-rows.md", FIRST.replace("input: `add 2 3`", "input:   `add  2 3`"))
        self.assertEqual(self.preserve().returncode, 0, self.preserve().stdout)

    def test_a_removed_row_is_listed(self):
        self.write(".pstack/spec-rows.md", FIRST.split("- id: A2")[0])
        self.assert_lists(self.preserve(), "row A2 was removed")

    def test_an_edited_earlier_test_needs_a_quoted_reason_added_by_this_task(self):
        self.write("tests/test_add.py", "assert 2 + 3 == 5.0  # B1\n")
        self.assert_lists(self.preserve(), "test tests/test_add.py changed")
        self.append(".pstack/spec-rows.md", "\n## specs/two.md\n\n- test: tests/test_add.py\n  reason: the output is a decimal now\n")
        self.assert_lists(self.preserve(), "test tests/test_add.py changed")
        self.append(".pstack/spec-rows.md", '- test: tests/test_add.py\n  reason: "Print the sum as a decimal."\n')
        self.assertEqual(self.preserve().returncode, 0)

    def test_a_reason_from_an_earlier_task_does_not_cover_a_new_edit(self):
        self.append(".pstack/spec-rows.md", '- test: tests/test_add.py\n  reason: "Print the sum of the arguments."\n')
        start = self.commit("second task")
        self.write("tests/test_add.py", "assert True\n")
        self.assert_lists(self.preserve(start), "test tests/test_add.py changed")

    def test_a_deleted_or_renamed_test_is_listed_as_deleted(self):
        self.git("mv", "tests/test_add.py", "tests/test_sum.py")
        self.assert_lists(self.preserve(), "test tests/test_add.py was deleted")
        self.assertNotIn("test_sum.py", self.preserve().stdout)

    def test_new_tests_and_source_changes_need_no_reason(self):
        self.write("tests/test_more.py", "assert True\n")
        self.write("add.py", "print(6)\n")
        self.assertEqual(self.preserve().returncode, 0)

    def test_test_file_names_across_languages(self):
        names = ("src/util_test.go", "web/app.test.ts", "spec/model_spec.rb", "src/FooTest.java", "__tests__/a.js")
        for name in names:
            self.write(name, "x\n")
        start = self.commit("tests in other languages")
        for name in (*names, "docs/testing.md", "src/latest.py"):
            self.write(name, "y\n")
        done = self.preserve(start)
        for name in names:
            self.assertIn(f"test {name} changed", done.stdout)
        self.assertNotIn("docs/testing.md", done.stdout)
        self.assertNotIn("latest.py", done.stdout)

    def test_a_malformed_row_is_listed(self):
        self.append(".pstack/spec-rows.md", "\n## specs/two.md\n\n- id: A1\n  quote: no quotes\n  expect: `1`\n")
        done = self.preserve()
        self.assert_lists(done, "row A1: every row needs an id of its own", "needs a double-quoted `quote:`")

    def test_an_indented_line_continues_the_value_above(self):
        self.write(".pstack/spec-rows.md", FIRST.replace("expect: `5`", "expect: two lines\n    `5`\n    `done`"))
        self.assert_lists(self.preserve(), "row A1 changed")

    def test_with_a_trunk_test_files_compare_against_the_merge_base(self):
        origin = self.repo.parent / "origin.git"
        self.git("clone", "-q", "--bare", str(self.repo), str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", "main")
        self.git("switch", "-q", "-c", "feature")
        self.write("tests/test_add.py", "assert True\n")
        start = self.commit("an earlier unmerged commit on the branch")
        done = self.preserve(start)
        self.assert_lists(done, "the merge base with origin/main", "test tests/test_add.py changed")

    def test_runs_from_a_subdirectory(self):
        self.write("tests/test_add.py", "assert True\n")
        self.assert_lists(self.preserve(cwd=self.repo / "tests"), "test tests/test_add.py changed")

    def test_no_start_commit_and_an_unknown_commit(self):
        self.assertEqual(self.preserve("no commits").returncode, 0)
        done = self.preserve("not-a-commit")
        self.assertEqual(done.returncode, 2)
        self.assertIn("names no commit", done.stderr)


if __name__ == "__main__":
    unittest.main()
