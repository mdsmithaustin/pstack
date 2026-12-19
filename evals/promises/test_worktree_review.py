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
        temporary = tempfile.TemporaryDirectory(prefix="pstack-worktree-review-", dir=PLAYBOOK.parents[3])
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root),
            "TMPDIR": str(self.root),
            "LC_ALL": "C",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Synthetic Fixture",
            "GIT_AUTHOR_EMAIL": "cleanup-fixture",
            "GIT_COMMITTER_NAME": "Synthetic Fixture",
            "GIT_COMMITTER_EMAIL": "cleanup-fixture",
        }
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git(self.repo, "init", "-q", "-b", "main", "--template=")
        self.git(self.repo, "config", "core.hooksPath", os.devnull)
        self.paths = ("unstaged.txt", "staged.txt", "skip.txt", "assume.txt", "retained.txt")
        for name in self.paths:
            (self.repo / name).write_text("base\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "base")
        self.examples = re.findall(r"`(git [^`]+)`", PLAYBOOK.read_text())

    def add_worktrees(self):
        self.live = self.root / "live worktree"
        self.git(self.repo, "worktree", "add", "-qb", "live", str(self.live))
        self.gone = self.root / "gone"
        self.git(self.repo, "worktree", "add", "-qb", "gone", str(self.gone))
        self.admin = Path(self.git(self.gone, "rev-parse", "--absolute-git-dir").strip().decode()).resolve(strict=True)
        self.assertTrue(self.admin.is_relative_to(self.root), self.admin)

    def git(self, cwd, *args, input=None):
        return subprocess.check_output(["git", "-C", cwd, *args], env=self.env, input=input)

    def example(self, prefix, *, expected=0, stage="", path=""):
        matches = [example for example in self.examples if example.startswith(prefix)]
        self.assertEqual(len(matches), 1, matches)
        template = matches[0]
        arguments = [
            arg.replace("<wt>", str(self.live))
            .replace("<admin>", str(self.admin))
            .replace("<safe-existing-directory>", str(self.root))
            .replace("<stage>", str(stage))
            .replace("<path>", path)
            for arg in template.split()
        ]
        result = subprocess.run(arguments, cwd=self.root, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def canary(self, name):
        return f"SYNTHETIC_CONTENT_{name}".encode()

    def assert_metadata(self, output):
        for name in self.paths:
            self.assertNotIn(self.canary(name), output)

    def test_live_metadata_and_private_review(self):
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")
        for name in self.paths[:-1]:
            (self.live / name).write_bytes(self.canary(name) + b"\n")
        self.git(self.live, "add", "staged.txt")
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
                index = subprocess.check_output(left, cwd=self.root, env=self.env)
                diff = subprocess.run(right, cwd=self.root, input=index, capture_output=True, env=self.env)
                self.assertEqual(diff.returncode, 1, diff.stderr)
                self.assertIn(self.canary(name), diff.stdout)
        self.assertEqual(self.example("git -C <wt> ls-files -v -z"), flags)

    def test_retained_metadata_quiet_status_and_private_review(self):
        self.add_worktrees()
        (self.gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        self.git(self.gone, "add", "retained.txt")
        shutil.rmtree(self.gone)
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

        self.git(self.root, f"--git-dir={self.admin}", f"--work-tree={self.root}", "read-tree", "HEAD")
        self.assertEqual(self.example(quiet), b"")
        (self.admin / "index").write_bytes(b"invalid index")
        self.assertEqual(self.example(quiet, expected=128), b"")

    def test_unmerged_stages_are_individually_available_for_private_review(self):
        self.add_worktrees()
        conflicts = {"staged.txt": (1, 2, 3), "retained.txt": (1, 3)}
        stage_records = set()
        for path, stages in conflicts.items():
            for stage in stages:
                blob = self.git(self.repo, "hash-object", "-w", "--stdin", input=self.canary(f"{path}:{stage}")).strip()
                stage_records.add(b"100644 " + blob + f" {stage}\t{path}".encode())
        for checkout in (self.live, self.gone):
            self.git(checkout, "update-index", "--force-remove", "--", *conflicts)
            self.git(checkout, "update-index", "--index-info", input=b"\n".join(sorted(stage_records)) + b"\n")
        shutil.rmtree(self.gone)

        status = self.example("git -C <wt> status --porcelain -z")
        live_stages = self.example("git -C <wt> ls-files --unmerged -z")
        retained_stages = self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> ls-files --stage -z")
        self.assertEqual(set(status.split(b"\0")) - {b""}, {b"UU staged.txt", b"DU retained.txt"})
        self.assertEqual(set(live_stages.split(b"\0")) - {b""}, stage_records)
        retained_conflicts = {
            record for record in retained_stages.split(b"\0")
            if record and record.split(b"\t")[0].split()[-1] != b"0"
        }
        self.assertEqual(retained_conflicts, stage_records)
        retained_paths = self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --name-status")
        self.assertEqual(retained_paths, b"U\0retained.txt\0U\0staged.txt\0")
        self.assertEqual(self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --quiet", expected=1), b"")
        self.assert_metadata(status + live_stages + retained_stages + retained_paths)

        for prefix in ("git -C <wt> cat-file blob", "git --git-dir=<admin> --work-tree=<safe-existing-directory> cat-file blob"):
            for path, stages in conflicts.items():
                for stage in stages:
                    with self.subTest(prefix=prefix, path=path, stage=stage):
                        self.assertEqual(self.example(prefix, stage=stage, path=path), self.canary(f"{path}:{stage}"))

    def test_gitlink_changes_remain_visible_with_ignore_submodules_all(self):
        module = self.root / "module source"
        module.mkdir()
        self.git(module, "init", "-q", "-b", "main", "--template=")
        commits = []
        for version in range(3):
            (module / "data.txt").write_bytes(self.canary(f"module:{version}"))
            self.git(module, "add", "data.txt")
            self.git(module, "commit", "-qm", f"version {version}")
            commits.append(self.git(module, "rev-parse", "HEAD").strip())
        old, staged, unstaged = commits
        self.git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{old.decode()},module")
        self.git(self.repo, "commit", "-qm", "add gitlink")
        self.add_worktrees()
        self.git(self.live, "clone", "-q", "--no-hardlinks", str(module), "module")
        self.git(self.live / "module", "checkout", "-q", "--detach", staged.decode())
        self.git(self.live, "add", "module")
        self.git(self.live / "module", "checkout", "-q", "--detach", unstaged.decode())
        self.git(self.gone, "update-index", "--cacheinfo", f"160000,{staged.decode()},module")
        self.git(self.repo, "config", "diff.ignoreSubmodules", "all")
        shutil.rmtree(self.gone)

        status = self.example("git -C <wt> status --porcelain -z")
        paths = self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --name-status")
        self.assertEqual(status, b"MM module\0")
        self.assertEqual(paths, b"M\0module\0")
        self.assertEqual(self.example("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --quiet", expected=1), b"")
        self.assertNotIn(self.canary("module"), status + paths)

        for prefix, before, after in (
            ("git -C <wt> diff --no-ext-diff --no-textconv --cached", old, staged),
            ("git -C <wt> diff --no-ext-diff --no-textconv --binary", staged, unstaged),
            ("git --git-dir=<admin> --work-tree=<safe-existing-directory> diff --cached --no-ext-diff", old, staged),
        ):
            with self.subTest(prefix=prefix):
                patch = self.example(prefix)
                self.assertIn(b"-Subproject commit " + before, patch)
                self.assertIn(b"+Subproject commit " + after, patch)


if __name__ == "__main__":
    unittest.main()
