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
HEADER = "id\tquote\tinput\texpect\n"


class Preserve(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write(".git/info/exclude", ".audit/\n")
        self.write("tests/test_add.py", '# A1 "Print the sum of the arguments."\nassert 2 + 3 == 5\n')
        self.write("add.py", "print(5)\n")
        self.start = self.commit("first task")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def rows(self, start, *lines, slug="two"):
        return self.write(f".audit/{slug}/spec-rows.tsv", f"# source: specs/{slug}.md\tstart: {start}\n" + HEADER
                          + "".join(line + "\n" for line in lines))

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def preserve(self, since=None, rows=None, cwd=None):
        extra = ["--rows", str(rows)] if rows else []
        return subprocess.run([sys.executable, str(SCRIPT), "--since", since or self.start, *extra], cwd=cwd or self.repo,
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

    def test_an_edited_earlier_test_needs_a_quoted_reason_line(self):
        self.write("tests/test_add.py", '# B1 "Print the sum as a decimal."\nassert 2 + 3 == 5.0\n')
        self.assert_lists(self.preserve(), "test tests/test_add.py changed", "test:tests/test_add.py<TAB>")
        unquoted = self.rows(self.start, "test:tests/test_add.py\tthe output is a decimal now\t\t")
        self.assert_lists(self.preserve(rows=unquoted), "test tests/test_add.py changed")
        reason = self.rows(self.start, "B1\t\"Print the sum as a decimal.\"\tadd 2 3\t5.0",
                           "test:tests/test_add.py\t\"Print the sum as a decimal.\"\t\t")
        self.assertEqual(self.preserve(rows=reason).returncode, 0, self.preserve(rows=reason).stdout)

    def test_a_short_start_commit_in_the_rows_file_matches(self):
        self.write("tests/test_add.py", "assert True\n")
        rows = self.rows(self.start[:8], 'test:tests/test_add.py\t"Print nothing."\t\t')
        self.assertEqual(self.preserve(rows=rows).returncode, 0)

    def test_a_leftover_rows_file_from_another_task_explains_nothing(self):
        leftover = self.rows(self.start, 'test:tests/test_add.py\t"Print the sum of the arguments."\t\t', slug="one")
        self.write("add.py", "print(2 + 3)\n")
        start = self.commit("second task")
        self.write("tests/test_add.py", "assert True\n")
        done = self.preserve(start, rows=leftover)
        self.assert_lists(done, "test tests/test_add.py changed", "it is a leftover from another task")
        self.assertEqual(self.git("status", "--porcelain"), "M tests/test_add.py")

    def test_a_missing_rows_file_is_a_usage_error(self):
        done = self.preserve(rows=self.repo / ".audit/none/spec-rows.tsv")
        self.assertEqual(done.returncode, 2)
        self.assertIn("is not a file", done.stderr)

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
