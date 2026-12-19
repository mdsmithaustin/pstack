import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PLAYBOOK = Path(__file__).resolve().parents[2] / "skills/poteto-mode/playbooks/worktree-cleanup.md"


class WorktreeReviewExamples(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="pstack-worktree-review-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Synthetic Fixture",
            "GIT_AUTHOR_EMAIL": "cleanup-fixture",
            "GIT_COMMITTER_NAME": "Synthetic Fixture",
            "GIT_COMMITTER_EMAIL": "cleanup-fixture",
        }
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main")
        self.git(self.repo, "config", "core.hooksPath", os.devnull)
        self.paths = ("unstaged.txt", "staged.txt", "skip.txt", "assume.txt", "retained.txt")
        for name in self.paths:
            (self.repo / name).write_text("base\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "base")
        self.live = self.root / "live worktree"
        self.git(self.repo, "worktree", "add", "-qb", "live", str(self.live))
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")
        for name in self.paths[:-1]:
            (self.live / name).write_bytes(self.canary(name) + b"\n")
        self.git(self.live, "add", "staged.txt")
        gone = self.root / "gone"
        self.git(self.repo, "worktree", "add", "-qb", "gone", str(gone))
        (gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        self.git(gone, "add", "retained.txt")
        self.admin = Path(self.git(gone, "rev-parse", "--absolute-git-dir").strip().decode())
        shutil.rmtree(gone)
        self.examples = re.findall(r"`(git [^`]+)`", PLAYBOOK.read_text())

    def git(self, cwd, *args):
        return subprocess.check_output(["git", "-C", cwd, *args], env=self.env)

    def example(self, prefix, *, expected=0):
        matches = [example for example in self.examples if example.startswith(prefix)]
        self.assertEqual(len(matches), 1, matches)
        template = matches[0]
        arguments = [
            arg.replace("<wt>", str(self.live))
            .replace("<admin>", str(self.admin))
            .replace("<safe-existing-directory>", str(self.root))
            for arg in template.split()
        ]
        self.assertNotIn("|", arguments)
        result = subprocess.run(arguments, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def canary(self, name):
        return f"SYNTHETIC_CONTENT_{name}".encode()

    def assert_metadata(self, output):
        for name in self.paths:
            self.assertNotIn(self.canary(name), output)

    def test_live_metadata_and_private_review(self):
        status = self.example("git -C <wt> status --porcelain -z")
        flags = self.example("git -C <wt> ls-files -v -z")
        self.assertEqual(set(status.split(b"\0")) - {b""}, {b" M unstaged.txt", b"M  staged.txt"})
        self.assertIn(b"S skip.txt\0", flags)
        self.assertIn(b"h assume.txt\0", flags)
        self.assert_metadata(status + flags)

        staged = self.example("git -C <wt> diff --no-ext-diff --no-textconv --cached")
        unstaged = self.example("git -C <wt> diff --no-ext-diff --no-textconv --binary")
        self.assertIn(self.canary("staged.txt"), staged)
        self.assertIn(self.canary("unstaged.txt"), unstaged)
        template, = [example for example in self.examples if example.startswith("git -C <wt> show :<path> |")]
        for name in ("skip.txt", "assume.txt"):
            with self.subTest(name=name):
                left, right = [
                    [arg.replace("<wt>", str(self.live)).replace("<path>", name) for arg in command.split()]
                    for command in template.split(" | ")
                ]
                index = subprocess.check_output(left, env=self.env)
                diff = subprocess.run(right, input=index, capture_output=True, env=self.env)
                self.assertEqual(diff.returncode, 1, diff.stderr)
                self.assertIn(self.canary(name), diff.stdout)
        self.assertEqual(self.example("git -C <wt> ls-files -v -z"), flags)

    def test_retained_metadata_quiet_status_and_private_review(self):
        index = self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> ls-files --stage -z")
        paths = self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --name-status")
        self.assertTrue((self.admin / "index").is_file())
        self.assertIn(b"retained.txt\0", index)
        self.assertEqual(paths, b"M\0retained.txt\0")
        quiet = "git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --quiet"
        self.assertEqual(self.example(quiet, expected=1), b"")
        self.assert_metadata(index + paths)
        patch = self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --no-ext-diff")
        self.assertIn(self.canary("retained.txt"), patch)

        subprocess.check_call(["git", f"--git-dir={self.admin}", f"--work-tree={self.root}", "read-tree", "HEAD"], env=self.env)
        self.assertEqual(self.example(quiet), b"")
        (self.admin / "index").write_bytes(b"invalid index")
        self.assertEqual(self.example(quiet, expected=128), b"")


if __name__ == "__main__":
    unittest.main()
