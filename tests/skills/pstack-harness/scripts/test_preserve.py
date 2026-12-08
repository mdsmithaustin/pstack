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
TESTS = ('SAMPLE = [2, 3]\n\n\n'
         'def test_sum():\n    # A1 "Print the sum of the arguments."\n    assert sum(SAMPLE) == 5\n\n\n'
         'def test_zero():\n    # A2 "With no arguments, print 0."\n    assert sum([]) == 0\n')
DECIMAL = '"Print the sum as a decimal."'


class Preserve(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write(".git/info/exclude", ".audit/\n")
        self.write("tests/test_add.py", TESTS)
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

    def assert_clear(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def change_test_sum(self):
        self.write("tests/test_add.py", TESTS.replace("assert sum(SAMPLE) == 5\n", "assert sum(SAMPLE) == 5.0\n")
                   + "\n\ndef test_negative():\n    assert sum([-1]) == -1\n")

    def test_an_unchanged_project_has_nothing_to_resolve(self):
        self.write("add.py", "print(2 + 3)\n")
        done = self.preserve()
        self.assert_clear(done)
        self.assertIn("0 to resolve", done.stdout)
        self.assertIn("this script ran none", done.stdout)

    def test_a_changed_earlier_test_is_listed_by_name_and_an_added_test_is_not(self):
        self.change_test_sum()
        done = self.preserve()
        self.assert_lists(done, "earlier test tests/test_add.py::test_sum changed")
        self.assertNotIn("test_zero", done.stdout)
        self.assertNotIn("test_negative", done.stdout)
        self.assertIn("1 to resolve", done.stdout)

    def test_the_message_says_what_a_reason_line_holds_and_where_the_rule_is(self):
        self.change_test_sum()
        done = self.preserve()
        self.assert_lists(done, "`test:<path>::<name>`", "the input that test sent", "double-quoted spec sentence",
                          "The preserve check", str(ROOT / "skills/poteto-mode/references/spec-rows.md"))

    def test_only_a_complete_line_for_the_test_itself_clears_it(self):
        self.change_test_sum()
        for line in (f"test:tests/test_add.py\t{DECIMAL}\t\t",
                     f"test:tests/test_add.py::test_sum\t{DECIMAL}\t\t",
                     "test:tests/test_add.py::test_sum\tthe sum is a decimal now\tadd 2 3\t",
                     f"test:tests/test_add.py::test_zero\t{DECIMAL}\tadd 2 3\t"):
            with self.subTest(line=line):
                self.assert_lists(self.preserve(rows=self.rows(self.start, line)), "tests/test_add.py::test_sum changed")
        self.assert_clear(self.preserve(rows=self.rows(self.start, f"test:tests/test_add.py::test_sum\t{DECIMAL}\tadd 2 3\t")))

    def test_a_removed_earlier_test_is_listed_as_removed(self):
        self.write("tests/test_add.py", TESTS.split("\n\n\ndef test_zero")[0] + "\n")
        done = self.preserve()
        self.assert_lists(done, "earlier test tests/test_add.py::test_zero was removed")
        self.assertNotIn("test_sum", done.stdout)

    def test_a_shared_input_the_earlier_tests_use_is_listed_by_name(self):
        self.write("tests/test_add.py", TESTS.replace("SAMPLE = [2, 3]", "SAMPLE = [2, 3.0]"))
        self.assert_lists(self.preserve(), "earlier test tests/test_add.py::SAMPLE changed")

    def test_a_method_is_named_with_its_class(self):
        self.write("tests/test_cls.py", "class TestAdd:\n    def test_one(self):\n        assert 1\n")
        start = self.commit("a test class")
        self.write("tests/test_cls.py", "class TestAdd:\n    def test_one(self):\n        assert 2\n")
        self.assert_lists(self.preserve(start), "earlier test tests/test_cls.py::TestAdd::test_one changed")

    def test_moving_a_test_or_editing_its_comments_changes_nothing(self):
        head, zero = TESTS.split("\n\n\ndef test_zero")
        self.write("tests/test_add.py", "def test_zero" + zero + "\n\n" + head.replace("# A1", "# A1, still") + "\n")
        self.assert_clear(self.preserve())

    def test_a_python_test_file_that_does_not_parse_is_listed_whole(self):
        self.write("tests/test_add.py", TESTS + "def broken(:\n")
        self.assert_lists(self.preserve(), "earlier test file tests/test_add.py changed")
        self.assert_clear(self.preserve(rows=self.rows(self.start, f"test:tests/test_add.py\t{DECIMAL}\t\t")))

    def test_a_rows_file_without_its_first_line_says_so(self):
        self.change_test_sum()
        rows = self.write(".audit/two/spec-rows.tsv", HEADER + f"test:tests/test_add.py::test_sum\t{DECIMAL}\tadd 2 3\t\n")
        done = self.preserve(rows=rows)
        self.assert_lists(done, "first line", f"start: {self.start}")
        self.assertNotIn("leftover", done.stdout)

    def test_a_short_start_commit_in_the_rows_file_matches(self):
        self.change_test_sum()
        rows = self.rows(self.start[:8], f"test:tests/test_add.py::test_sum\t{DECIMAL}\tadd 2 3\t")
        self.assert_clear(self.preserve(rows=rows))

    def test_a_leftover_rows_file_from_another_task_explains_nothing(self):
        leftover = self.rows(self.start, f"test:tests/test_add.py::test_sum\t{DECIMAL}\tadd 2 3\t", slug="one")
        self.write("add.py", "print(2 + 3)\n")
        start = self.commit("second task")
        self.change_test_sum()
        done = self.preserve(start, rows=leftover)
        self.assert_lists(done, "tests/test_add.py::test_sum changed", "it is a leftover from another task")
        self.assertEqual(self.git("status", "--porcelain"), "M tests/test_add.py")

    def test_a_missing_rows_file_is_a_usage_error(self):
        done = self.preserve(rows=self.repo / ".audit/none/spec-rows.tsv")
        self.assertEqual(done.returncode, 2)
        self.assertIn("is not a file", done.stderr)

    def test_a_deleted_or_renamed_test_file_lists_each_test_as_removed(self):
        self.git("mv", "tests/test_add.py", "tests/test_total.py")
        done = self.preserve()
        self.assert_lists(done, "tests/test_add.py::test_sum was removed", "tests/test_add.py::test_zero was removed")
        self.assertNotIn("test_total.py", done.stdout)

    def test_new_tests_and_source_changes_need_no_reason(self):
        self.write("tests/test_more.py", "def test_more():\n    assert True\n")
        self.write("add.py", "print(6)\n")
        self.assert_clear(self.preserve())

    def test_other_test_files_are_listed_whole_across_languages(self):
        names = ("src/util_test.go", "web/app.test.ts", "spec/model_spec.rb", "src/FooTest.java", "__tests__/a.js")
        for name in names:
            self.write(name, "x\n")
        start = self.commit("tests in other languages")
        for name in (*names, "docs/testing.md", "src/latest.py"):
            self.write(name, "y\n")
        done = self.preserve(start)
        for name in names:
            self.assertIn(f"earlier test file {name} changed", done.stdout)
        self.assertNotIn("docs/testing.md", done.stdout)
        self.assertNotIn("latest.py", done.stdout)
        self.assert_clear(self.preserve(start, self.rows(start, *(f'test:{name}\t"Print y."\t\t' for name in names))))

    def test_with_a_trunk_test_files_compare_against_the_merge_base(self):
        origin = self.repo.parent / "origin.git"
        self.git("clone", "-q", "--bare", str(self.repo), str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", "main")
        self.git("switch", "-q", "-c", "feature")
        self.change_test_sum()
        start = self.commit("an earlier unmerged commit on the branch")
        done = self.preserve(start)
        self.assert_lists(done, "the merge base with origin/main", "tests/test_add.py::test_sum changed")

    def test_runs_from_a_subdirectory(self):
        self.change_test_sum()
        self.assert_lists(self.preserve(cwd=self.repo / "tests"), "tests/test_add.py::test_sum changed")

    def test_no_start_commit_and_an_unknown_commit(self):
        self.assertEqual(self.preserve("no commits").returncode, 0)
        done = self.preserve("not-a-commit")
        self.assertEqual(done.returncode, 2)
        self.assertIn("names no commit", done.stderr)


if __name__ == "__main__":
    unittest.main()
