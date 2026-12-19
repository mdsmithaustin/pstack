import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLAYBOOK = Path(__file__).resolve().parents[2] / "skills/poteto-mode/playbooks/worktree-cleanup.md"
STATE_SCRIPT = PLAYBOOK.parent.parent / "scripts/worktree-review-state.py"
AUDIT_SCRIPT = PLAYBOOK.parent.parent / "scripts/worktree-audit.sh"
LIVE_GIT = "git -C <wt> --no-optional-locks -c core.sparseCheckout=false"
RETAINED_GIT = "git -C <safe-existing-directory> --git-dir=<admin> --work-tree=<safe-existing-directory> --no-optional-locks -c core.sparseCheckout=false"
REVIEW_EXAMPLE = 'python3 "<installed skills root>/poteto-mode/scripts/worktree-review-state.py"'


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
        self.examples = re.findall(r"`((?:git|python3) [^`]+)`", PLAYBOOK.read_text())

    def add_worktrees(self):
        self.live = self.root / "live worktree"
        self.git(self.repo, "worktree", "add", "-qb", "live", str(self.live))
        self.gone = self.root / "gone"
        self.git(self.repo, "worktree", "add", "-qb", "gone", str(self.gone))
        self.admin = Path(self.git(self.gone, "rev-parse", "--absolute-git-dir").strip().decode()).resolve(strict=True)
        self.assertTrue(self.admin.is_relative_to(self.root), self.admin)

    def git(self, cwd, *args, input=None):
        return subprocess.check_output(["git", "-C", cwd, *args], env=self.env, input=input)

    def synthetic_index_listing(self):
        listing = self.root / "index-listing"
        bin_dir = self.root / "listing-bin"
        bin_dir.mkdir()
        wrapper = bin_dir / "git"
        real_git = shutil.which("git", path=self.env["PATH"])
        self.assertIsNotNone(real_git)
        source = '''import json, os, shutil, sys
args = sys.argv[1:]
suffix = json.loads(os.environ["SYNTHETIC_LISTING_ARGS"])
if args[-len(suffix):] == suffix:
    with open(os.environ["SYNTHETIC_LISTING_FILE"], "rb") as stream:
        shutil.copyfileobj(stream, sys.stdout.buffer)
    sys.stdout.buffer.flush()
    status = int(os.environ.get("SYNTHETIC_LISTING_EXIT", "0"))
    if status:
        print("SYNTHETIC_PRIVATE_GIT_DIAGNOSTIC", file=sys.stderr)
    sys.exit(status)
os.execv(os.environ["SYNTHETIC_REAL_GIT"], [os.environ["SYNTHETIC_REAL_GIT"], *args])
'''
        wrapper.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-c", source]) + ' "$@"\n')
        wrapper.chmod(0o700)
        self.env.update(PATH=str(bin_dir) + os.pathsep + self.env["PATH"],
                        SYNTHETIC_REAL_GIT=real_git, SYNTHETIC_LISTING_FILE=str(listing))
        return listing

    def example(self, prefix, *, expected=0, stage="", path="", paths=(), handle="", cwd=None, silent=False):
        template = next(example for example in self.examples if example.startswith(prefix))
        arguments = [
            arg.replace("<wt>", str(self.live))
            .replace("<admin>", str(self.admin))
            .replace("<safe-existing-directory>", str(self.root))
            .replace("<stage>", str(stage))
            .replace("<path>", path)
            .replace("<reviewed-handle>", handle)
            .replace("<installed skills root>/poteto-mode/scripts/worktree-review-state.py", str(STATE_SCRIPT))
            for arg in shlex.split(template)
        ]
        if arguments[0] == "python3":
            arguments[0] = sys.executable
        if arguments[-2:] == [">/dev/null", "2>&1"]:
            arguments = ["sh", "-c", shlex.join(arguments[:-2] + list(paths)) + " >/dev/null 2>&1"]
            silent = True
        else:
            arguments += list(paths)
        result = subprocess.run(arguments, cwd=self.root if cwd is None else cwd, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        if silent:
            self.assertEqual(result.stdout + result.stderr, b"")
        return result.stdout

    def canary(self, name):
        return f"SYNTHETIC_CONTENT_{name}".encode()

    def assert_metadata(self, output):
        for name in self.paths:
            self.assertNotIn(self.canary(name), output)

    def review_state(self, *args, expected=0):
        result = subprocess.run([sys.executable, STATE_SCRIPT, *args], cwd=self.root, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assert_metadata(result.stdout + result.stderr)
        if expected:
            self.assertEqual(result.stdout, b"")
            return
        state = json.loads(result.stdout)
        if "--expect" in args:
            self.assertEqual(state, {"status": "match"})
        else:
            self.assertEqual(state["status"], "recorded")
            self.assertRegex(state["approval"], r"\A[0-9a-f]{32}\Z")
        return state

    def retire_review(self, handle, expected=0):
        result = self.example(f"{REVIEW_EXAMPLE} --retire", expected=expected, handle=handle)
        if expected:
            self.assertEqual(result, b"")
        else:
            self.assertEqual(json.loads(result), {"status": "retired"})

    def flagged_diff(self, name):
        template = next(example for example in self.examples if example.startswith(f"{LIVE_GIT} show :0:<path> |"))
        left, right = [
            [arg.replace("<wt>", str(self.live)).replace("<path>", name) for arg in command.split()]
            for command in template.split(" | ")
        ]
        index = subprocess.check_output(left, cwd=self.root, env=self.env)
        diff = subprocess.run(right, cwd=self.root, input=index, capture_output=True, env=self.env)
        self.assertEqual(diff.returncode, 1, diff.stderr)
        return index, diff.stdout

    def audit_environment(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for tool in ("origin", "gh"):
            stub = bin_dir / tool
            stub.write_text("#!/bin/sh\nexit 1\n")
            stub.chmod(0o755)
        return dict(self.env, PATH=str(bin_dir) + os.pathsep + self.env["PATH"])

    def audit_row(self, env):
        output = subprocess.check_output(["bash", AUDIT_SCRIPT, "-b", "main", self.repo], cwd=self.root, env=env)
        return next(row for row in (line.split(b"\t") for line in output.splitlines()) if len(row) == 9 and row[-1] == os.fsencode(self.live))

    def test_live_metadata_and_private_review(self):
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")
        for name in self.paths[:-1]:
            (self.live / name).write_bytes(self.canary(name) + b"\n")
        self.git(self.live, "add", "staged.txt")
        status = self.example(f"{LIVE_GIT} status --porcelain -z")
        flags = self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>")
        self.assertEqual(set(status.split(b"\0")) - {b""}, {b" M unstaged.txt", b"M  staged.txt"})
        self.assertEqual(json.loads(flags), [{"path": "assume.txt", "flag": "h"}, {"path": "skip.txt", "flag": "S"}])
        self.assert_metadata(status + flags)
        reviewed = {name: self.review_state(self.live, name)["approval"] for name in self.paths[:-1]}

        staged = self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --cached")
        unstaged = self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --binary")
        self.assertIn(self.canary("staged.txt"), staged)
        self.assertIn(self.canary("unstaged.txt"), unstaged)
        for name in ("skip.txt", "assume.txt"):
            with self.subTest(name=name):
                index, diff = self.flagged_diff(name)
                self.assertEqual(index, b"base\n")
                self.assertIn(self.canary(name), diff)
        self.assertEqual(self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>"), flags)
        for name, handle in reviewed.items():
            self.review_state("--expect", handle, self.live, name)

    def test_retained_metadata_quiet_status_and_private_review(self):
        self.add_worktrees()
        choice = "choice\tline\n.txt"
        (self.gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        (self.gone / choice).write_bytes(b"1\n")
        self.git(self.gone, "add", "--", "retained.txt", choice)
        candidate_ids = [self.git(self.repo, "hash-object", "--stdin", input=value).strip() for value in (b"0\n", b"1\n", self.canary("retained.txt"))]
        shutil.rmtree(self.gone)
        index = self.example(f"{REVIEW_EXAMPLE} --retained-admin <admin> --inventory")
        paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status")
        self.assertTrue((self.admin / "index").is_file())
        self.assertEqual(json.loads(index), [])
        for blob in candidate_ids:
            self.assertNotIn(blob, index)
        self.assertEqual(paths, b"A\0" + choice.encode() + b"\0M\0retained.txt\0")
        quiet = f"{RETAINED_GIT} diff --cached --quiet"
        self.assertEqual(self.example(quiet, expected=1), b"")
        self.assert_metadata(index + paths)
        patch = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff")
        self.assertIn(self.canary("retained.txt"), patch)

        self.git(self.root, f"--git-dir={self.admin}", f"--work-tree={self.root}", "read-tree", "HEAD")
        self.assertEqual(self.example(quiet), b"")
        (self.admin / "index").write_bytes(b"invalid index")
        self.assertEqual(self.example(quiet, expected=128), b"")
        self.assertEqual(self.example(f"{REVIEW_EXAMPLE} --retained-admin <admin> --inventory", expected=2), b"")

    def test_retained_review_covers_paths_outside_nested_cwd(self):
        self.add_worktrees()
        nested = self.root / "nested"
        nested.mkdir()
        (self.gone / "nested").mkdir()
        (self.gone / "nested/inside.txt").write_bytes(self.canary("nested/inside.txt"))
        (self.gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        self.git(self.gone, "add", "--", "nested/inside.txt", "retained.txt")
        self.git(self.repo, "config", "diff.relative", "true")
        shutil.rmtree(self.gone)
        handle = self.review_state("--retained-admin", self.admin, self.root)["approval"]

        quiet = f"{RETAINED_GIT} diff --cached --quiet"
        names = f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status"
        private = f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff"
        self.assertEqual(self.example(quiet, expected=1, cwd=nested), b"")
        self.assertEqual(self.example(names, cwd=nested), b"A\0nested/inside.txt\0M\0retained.txt\0")
        patch = self.example(private, cwd=nested)
        self.assertIn(self.canary("retained.txt"), patch)
        self.assertIn(self.canary("nested/inside.txt"), patch)
        inventory = self.example(f"{REVIEW_EXAMPLE} --retained-admin <admin> --inventory", cwd=nested)
        self.assertEqual(json.loads(inventory), [])
        self.review_state("--retained-admin", self.admin, "--expect", handle, self.root)

        self.git(self.root, f"--git-dir={self.admin}", f"--work-tree={self.root}", "update-index", "--force-remove", "--", "nested/inside.txt")
        self.assertEqual(self.example(quiet, expected=1, cwd=nested), b"")
        self.assertEqual(self.example(names, cwd=nested), b"M\0retained.txt\0")
        self.assertIn(self.canary("retained.txt"), self.example(private, cwd=nested))
        self.review_state("--retained-admin", self.admin, "--expect", handle, self.root, expected=1)

    def test_unmerged_stages_are_individually_available_for_private_review(self):
        self.add_worktrees()
        conflicts = {"staged.txt": (1, 2, 3), "retained.txt": (1, 3)}
        stage_records = set()
        contents = {}
        blob_ids = set()
        for path, stages in conflicts.items():
            for stage in stages:
                value = {1: b"0\n", 3: b"1\n"}[stage] if path == "retained.txt" else self.canary(f"{path}:{stage}")
                contents[path, stage] = value
                blob = self.git(self.repo, "hash-object", "-w", "--stdin", input=value).strip()
                blob_ids.add(blob)
                stage_records.add(b"100644 " + blob + f" {stage}\t{path}".encode())
        for checkout in (self.live, self.gone):
            self.git(checkout, "update-index", "--force-remove", "--", *conflicts)
            self.git(checkout, "update-index", "--index-info", input=b"\n".join(sorted(stage_records)) + b"\n")
        (self.gone / "unstaged.txt").write_bytes(self.canary("unstaged.txt"))
        self.git(self.gone, "add", "--", "unstaged.txt")
        shutil.rmtree(self.gone)

        status = self.example(f"{LIVE_GIT} status --porcelain -z")
        live_stages = self.example(f"{REVIEW_EXAMPLE} --inventory -- <wt>")
        retained_stages = self.example(f"{REVIEW_EXAMPLE} --retained-admin <admin> --inventory")
        self.assertEqual(set(status.split(b"\0")) - {b""}, {b"UU staged.txt", b"DU retained.txt"})
        expected = [{"mode": "100644", "stage": stage, "path": path} for path, stage in sorted(contents)]
        self.assertEqual(json.loads(live_stages), expected)
        self.assertEqual(json.loads(retained_stages), expected)
        blob_ids.add(self.git(self.repo, "hash-object", "--stdin", input=b"base\n").strip())
        for blob in blob_ids:
            self.assertNotIn(blob, live_stages + retained_stages)
        retained_paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status")
        self.assertEqual(retained_paths, b"U\0retained.txt\0U\0staged.txt\0M\0unstaged.txt\0")
        self.assertEqual(self.example(f"{RETAINED_GIT} diff --cached --quiet", expected=1), b"")
        self.assert_metadata(status + live_stages + retained_stages + retained_paths)

        for name, stages in conflicts.items():
            state = self.review_state(self.live, name)
            self.assertEqual({entry["stage"] for entry in state["index"]}, set(stages))
        retained_state = self.review_state("--retained-admin", self.admin, self.root)
        self.review_state("--retained-admin", self.admin, "--expect", retained_state["approval"], self.root)

        for prefix in (f"{LIVE_GIT} cat-file blob :<stage>:<path>", f"{RETAINED_GIT} cat-file blob :<stage>:<path>"):
            for path, stages in conflicts.items():
                for stage in stages:
                    with self.subTest(prefix=prefix, path=path, stage=stage):
                        self.assertEqual(self.example(prefix, stage=stage, path=path), contents[path, stage])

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

        status = self.example(f"{LIVE_GIT} status --porcelain -z")
        paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status")
        inventory = self.example(f"{REVIEW_EXAMPLE} --retained-admin <admin> --inventory")
        self.assertEqual(status, b"MM module\0")
        self.assertEqual(paths, b"M\0module\0")
        self.assertEqual(json.loads(inventory), [])
        self.assertNotIn(staged, inventory)
        self.assertEqual(self.example(f"{RETAINED_GIT} diff --cached --quiet", expected=1), b"")
        self.assertNotIn(self.canary("module"), status + paths)

        for prefix, before, after in (
            (f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --cached", old, staged),
            (f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --binary", staged, unstaged),
            (f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff", old, staged),
        ):
            with self.subTest(prefix=prefix):
                patch = self.example(prefix)
                self.assertIn(b"-Subproject commit " + before, patch)
                self.assertIn(b"+Subproject commit " + after, patch)

    def test_flag_inventory_reports_only_present_flagged_paths(self):
        unusual = "flagged\tline\n.txt"
        (self.repo / unusual).write_bytes(b"base\n")
        self.git(self.repo, "add", "--", unusual)
        self.git(self.repo, "commit", "-qm", "track unusual path")
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt", "assume.txt", "retained.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt", unusual)
        (self.live / "retained.txt").unlink()
        (self.live / "skip.txt").unlink()
        (self.live / "skip.txt").symlink_to("missing-target")
        self.assertFalse((self.live / "skip.txt").exists())
        self.assertTrue((self.live / "skip.txt").is_symlink())
        index = Path(os.fsdecode(self.git(self.live, "rev-parse", "--path-format=absolute", "--git-path", "index").removesuffix(b"\n")))
        before = index.read_bytes()
        inventory = f"{REVIEW_EXAMPLE} --flagged -- <wt>"
        flags = self.example(inventory)
        self.assertEqual(json.loads(flags), [{"path": "assume.txt", "flag": "s"},
                                            {"path": unusual, "flag": "h"},
                                            {"path": "skip.txt", "flag": "S"}])
        self.assert_metadata(flags)
        self.assertEqual(index.read_bytes(), before)
        index.write_bytes(b"invalid index")
        self.assertEqual(self.example(inventory, expected=2), b"")

    def test_large_index_streams_preserve_memory_and_exact_records(self):
        unusual = "☃\tline\n.txt"
        (self.repo / unusual).write_bytes(b"base\n")
        self.git(self.repo, "add", "--", unusual)
        self.git(self.repo, "commit", "-qm", "track unusual path")
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "--", unusual)
        blob = self.git(self.repo, "rev-parse", f"HEAD:{unusual}").strip()
        shutil.rmtree(self.gone)
        listing = self.synthetic_index_listing()
        retained = ("--retained-admin", str(self.admin), str(self.root))

        def write_listing(count, prefix, last_prefix):
            length = 256 - len(prefix) - 1
            padding = 256 - len(last_prefix) - 2 - len(prefix) - 1
            with listing.open("wb") as stream:
                for number in range(count):
                    name = f"ordinary-{number:05d}".encode().ljust(length, b"x")
                    stream.write(prefix + name + b"\0")
                stream.write(prefix + b"padding".ljust(padding, b"x") + b"\0")
                stream.write(last_prefix + os.fsencode(unusual) + b"\0")

        def measure(*args):
            program = "import runpy, sys, tracemalloc; sys.argv = sys.argv[1:]; tracemalloc.start(); runpy.run_path(sys.argv[0], run_name='__main__'); print(tracemalloc.get_traced_memory()[1], file=sys.stderr)"
            result = subprocess.run([sys.executable, "-c", program, STATE_SCRIPT, *args], cwd=self.root, env=self.env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_metadata(result.stdout)
            return json.loads(result.stdout), int(result.stderr)

        for args, prefix, last_prefix, actions in (
            (("ls-files", "-v", "-z"), b"H ", b"S ", (("--flagged", "--", str(self.live)), retained)),
            (("ls-files", "--stage", "-z"), b"100644 " + blob + b" 0\t", b"100644 " + blob + b" 0\t", (retained,)),
        ):
            self.env["SYNTHETIC_LISTING_ARGS"] = json.dumps(args)
            for action in actions:
                with self.subTest(args=args, action=action[0]):
                    write_listing(255, prefix, last_prefix)
                    small, small_peak = measure(*action)
                    write_listing(32767, prefix, last_prefix)
                    large, large_peak = measure(*action)
                    self.assertGreater(listing.stat().st_size, 8_000_000)
                    self.assertLess(large_peak - small_peak, 2 * 1024 * 1024)
                    if action == retained:
                        self.assertEqual(set(large), {"approval", "status"})
                        self.assertEqual(large["status"], "recorded")
                        self.review_state("--expect", large["approval"], *retained)
                        self.review_state("--expect", small["approval"], *retained, expected=1)
                        with listing.open("ab") as stream:
                            stream.write(prefix + b"late-path\0")
                        self.review_state("--expect", large["approval"], *retained, expected=1)
                    else:
                        self.assertEqual(small, [{"path": unusual, "flag": "S"}])
                        self.assertEqual(large, small)

        self.env["SYNTHETIC_LISTING_ARGS"] = json.dumps(["ls-files", "--unmerged", "-z"])
        prefix = b"100644 " + blob + b" 1\t"
        write_listing(255, prefix, prefix)
        entries = json.loads(self.example(f"{REVIEW_EXAMPLE} --inventory -- <wt>"))
        self.assertEqual(len(entries), 257)
        self.assertEqual(entries[-1], {"path": unusual, "mode": "100644", "stage": 1})

    def test_streamed_index_reads_reject_partial_malformed_and_failed_output(self):
        self.add_worktrees()
        blob = self.git(self.repo, "rev-parse", "HEAD:skip.txt").strip()
        shutil.rmtree(self.gone)
        listing = self.synthetic_index_listing()
        retained = ("--retained-admin", str(self.admin), str(self.root))
        for args, record, actions in (
            (("ls-files", "-v", "-z"), b"S skip.txt\0", (("--flagged", "--", str(self.live)), retained)),
            (("ls-files", "--unmerged", "-z"), b"100644 " + blob + b" 1\tskip.txt\0", (("--inventory", "--", str(self.live)), ("--inventory", *retained))),
            (("ls-files", "--stage", "-z"), b"100644 " + blob + b" 0\tskip.txt\0", (retained,)),
        ):
            self.env["SYNTHETIC_LISTING_ARGS"] = json.dumps(args)
            for suffix, status in ((b"", 7), (b"unterminated", 0), (b"malformed\0", 0)):
                listing.write_bytes(record + suffix)
                self.env["SYNTHETIC_LISTING_EXIT"] = str(status)
                for action in actions:
                    with self.subTest(args=args, action=action[0], suffix=suffix, status=status):
                        result = subprocess.run([sys.executable, STATE_SCRIPT, *action], cwd=self.root, env=self.env, capture_output=True)
                        self.assertEqual(result.returncode, 2)
                        self.assertEqual(result.stdout, b"")
                        self.assertEqual(result.stderr, b"Cannot establish review state; hold the worktree.\n")
                        self.assertFalse(list(self.root.glob("pstack-worktree-review-*")))

    def test_flagged_mode_and_symlink_replacement_are_visible(self):
        self.git(self.repo, "config", "core.fileMode", "true")
        link = self.repo / "skip.txt"
        link_target = self.canary("skip.txt").decode()
        link.unlink()
        link.symlink_to(link_target)
        self.git(self.repo, "add", "skip.txt")
        self.git(self.repo, "commit", "-qm", "track symlink")
        self.add_worktrees()

        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        original_mode = self.review_state(self.live, "assume.txt")
        original_link = self.review_state(self.live, "skip.txt")
        (self.live / "assume.txt").chmod(0o755)
        (self.live / "skip.txt").unlink()
        (self.live / "skip.txt").write_text(link_target)

        self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"")
        mode = self.review_state(self.live, "assume.txt")
        replacement = self.review_state(self.live, "skip.txt")
        self.assertEqual(mode["index"][0]["mode"], "100644")
        self.assertEqual(mode["worktree"]["git_mode"], "100755")
        self.assertEqual((self.live / "assume.txt").read_bytes(), b"base\n")
        self.assertEqual(replacement["index"][0]["mode"], "120000")
        self.assertEqual(replacement["worktree"]["git_mode"], "100644")
        self.assertEqual((self.live / "skip.txt").read_bytes(), link_target.encode())
        self.assertEqual(original_link["worktree"]["git_mode"], "120000")
        self.assertEqual(self.example(f"{LIVE_GIT} cat-file blob :0:<path>", path="skip.txt"), link_target.encode())
        for name, original in (("assume.txt", original_mode), ("skip.txt", original_link)):
            self.review_state("--expect", original["approval"], self.live, name, expected=1)
        flags = self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>")
        self.assertEqual(json.loads(flags), [{"path": "assume.txt", "flag": "h"}, {"path": "skip.txt", "flag": "S"}])

    @unittest.skipUnless(shutil.which("rg") and shutil.which("jq"), "worktree-audit.sh shells out to rg and jq")
    def test_flag_inventory_and_audit_refuse_symlink_parents(self):
        child = "config/local.env"
        (self.repo / "config").mkdir()
        (self.repo / child).write_bytes(b"base\n")
        (self.repo / "skip.txt").unlink()
        (self.repo / "skip.txt").symlink_to("missing-target")
        self.git(self.repo, "add", "--", child, "skip.txt")
        self.git(self.repo, "commit", "-qm", "track flagged paths")
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "--", child, "skip.txt")
        env = self.audit_environment()
        inventory = f"{REVIEW_EXAMPLE} --flagged -- <wt>"
        self.assertTrue((self.live / "skip.txt").is_symlink())
        self.assertFalse((self.live / "skip.txt").exists())
        self.assertEqual(json.loads(self.example(inventory)), [{"path": child, "flag": "S"}, {"path": "skip.txt", "flag": "S"}])
        row = self.audit_row(env)
        self.assertEqual((row[3], row[7]), (b"wip:2", b"hold-wip"))

        external = self.root / "external"
        external.mkdir()
        external_child = external / "local.env"
        marker = self.canary("external-file")
        external_child.write_bytes(marker)
        shutil.rmtree(self.live / "config")
        (self.live / "config").symlink_to(external, target_is_directory=True)
        outputs = []
        for present in (True, False):
            with self.subTest(external_child_present=present):
                if not present:
                    external_child.unlink()
                result = subprocess.run([sys.executable, STATE_SCRIPT, "--flagged", "--", self.live],
                                        cwd=self.root, env=self.env, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(child.encode(), result.stderr)
                self.assertNotIn(os.fsencode(external), result.stderr)
                outputs.append(result.stderr)
                listing = subprocess.check_output(["bash", AUDIT_SCRIPT, "-b", "main", self.repo], cwd=self.root, env=env)
                row = next(row for row in (line.split(b"\t") for line in listing.splitlines()) if len(row) == 9 and row[-1] == os.fsencode(self.live))
                self.assertEqual((row[3], row[7]), (b"unreadable", b"hold-kept"))
                self.assertNotIn(os.fsencode(external), listing)
                self.assertNotIn(child.encode(), listing)
                self.assertNotIn(marker, listing + result.stderr)
                self.review_state(self.live, child, expected=2)
        self.assertEqual(outputs[0], outputs[1])

    def test_flagged_binary_inequality_has_private_versions_for_review(self):
        paths = ("skip.txt", "assume.txt")
        for name in paths:
            (self.repo / name).write_bytes(b"\0" + self.canary(name + ":before") + b"\xff")
        self.git(self.repo, "add", "--", *paths)
        self.git(self.repo, "commit", "-qm", "track binary files")
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")

        for name in paths:
            with self.subTest(name=name):
                before = b"\0" + self.canary(name + ":before") + b"\xff"
                after = b"\0" + self.canary(name + ":after") + b"\xff"
                (self.live / name).write_bytes(after)
                reviewed = self.review_state(self.live, name)
                index, diff = self.flagged_diff(name)
                self.assertEqual(index, before)
                self.assertIn(b"Binary files", diff)
                self.assertNotIn(self.canary(name + ":before"), diff)
                self.assertNotIn(self.canary(name + ":after"), diff)
                private_index = self.example(f"{LIVE_GIT} cat-file blob :0:<path>", path=name)
                self.assertEqual(private_index, before)
                self.assertEqual((self.live / name).read_bytes(), after)
                self.review_state("--expect", reviewed["approval"], self.live, name)
        self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"")
        flags = self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>")
        self.assertEqual(json.loads(flags), [{"path": "assume.txt", "flag": "h"}, {"path": "skip.txt", "flag": "S"}])

    def test_private_state_output_uses_opaque_handles_for_low_entropy_values(self):
        link = self.repo / "assume.txt"
        link.unlink()
        link.symlink_to("off")
        self.git(self.repo, "add", "assume.txt")
        self.git(self.repo, "commit", "-qm", "track symlink")
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")

        for name, mode, flag, values in (("skip.txt", "100644", "S", (b"0\n", b"1\n")),
                                         ("assume.txt", "120000", "h", (b"off", b"on"))):
            with self.subTest(name=name):
                path = self.live / name
                handles = []
                for value in values:
                    if mode == "120000":
                        path.unlink()
                        path.symlink_to(os.fsdecode(value))
                    else:
                        path.write_bytes(value)
                    expected = {
                        "status": "recorded",
                        "index": [{"mode": mode, "stage": 0}],
                        "flags": [flag],
                        "worktree": {"git_mode": mode, "permissions": stat.S_IMODE(path.lstat().st_mode)},
                    }
                    if handles:
                        self.review_state("--expect", handles[-1], self.live, name, expected=1)
                    for _ in range(2):
                        public = self.review_state(self.live, name)
                        handle = public.pop("approval")
                        self.assertEqual(public, expected)
                        self.assertNotIn(handle, handles)
                        handles.append(handle)
                        for candidate in values:
                            self.assertNotIn(hashlib.sha256(candidate).hexdigest(), json.dumps(public))
                        self.review_state("--expect", handle, self.live, name)

        (self.gone / "retained.txt").write_bytes(b"1\n")
        self.git(self.gone, "add", "retained.txt")
        shutil.rmtree(self.gone)
        retained = self.review_state("--retained-admin", self.admin, self.root)
        self.assertEqual(set(retained), {"status", "approval"})
        self.review_state("--expect", retained["approval"], "--retained-admin", self.admin, self.root)

    def test_failed_recording_removes_only_its_new_receipt(self):
        self.add_worktrees()
        existing_handle = self.review_state(self.live, "staged.txt")["approval"]
        existing = self.root / f"pstack-worktree-review-{existing_handle}"
        before = existing.read_bytes()
        new_handle = "1" * 32 if existing_handle != "1" * 32 else "2" * 32
        receipt = self.root / f"pstack-worktree-review-{new_handle}"
        program = '''import importlib.util, os, sys, tempfile
from pathlib import Path

script, failure, handle = sys.argv[1:4]
sys.argv = [script, *sys.argv[4:]]
spec = importlib.util.spec_from_file_location("review_state", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.secrets.token_hex = lambda size: handle
real_fdopen = os.fdopen
real_close = os.close
recording_fd = None

class FailingWriter:
    def __init__(self, stream):
        self.stream = stream

    def __enter__(self):
        self.stream.__enter__()
        return self

    def write(self, payload):
        if failure in ("write", "short-write", "flush"):
            count = self.stream.write(payload[:5])
            if failure == "write":
                raise OSError("SYNTHETIC_PRIVATE_WRITE_FAILURE")
            return count if failure == "short-write" else len(payload)
        return self.stream.write(payload)

    def __exit__(self, *exc):
        result = self.stream.__exit__(*exc)
        if failure == "replace":
            name = Path(tempfile.gettempdir()) / module.receipt_name(handle)
            name.unlink()
            name.write_bytes(b"unrelated replacement")
            name.chmod(0o600)
        if failure in ("flush", "close", "replace"):
            raise OSError("SYNTHETIC_PRIVATE_CLOSE_FAILURE")
        return result

def fdopen(fd, mode, *args, **kwargs):
    global recording_fd
    stream = real_fdopen(fd, mode, *args, **kwargs)
    if mode == "wb":
        recording_fd = fd
        return FailingWriter(stream)
    return stream

def close(fd):
    real_close(fd)
    if failure == "descriptor-close" and fd == recording_fd:
        raise OSError("SYNTHETIC_PRIVATE_CLOSE_FAILURE")

def reject_metadata(state):
    raise ValueError("SYNTHETIC_PRIVATE_METADATA_FAILURE")

if failure == "validation":
    os.umask(0o777)
elif failure == "metadata":
    module.review_metadata = reject_metadata
os.fdopen = fdopen
os.close = close
module.main()
'''
        for failure in ("validation", "metadata", "write", "short-write", "flush", "close", "descriptor-close", "replace"):
            with self.subTest(failure=failure):
                result = subprocess.run([sys.executable, "-c", program, STATE_SCRIPT, failure, new_handle, self.live, "staged.txt"],
                                        cwd=self.root, env=self.env, capture_output=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(result.stderr, b"Cannot establish review state; hold the worktree.\n")
                if failure == "replace":
                    self.assertEqual(receipt.read_bytes(), b"unrelated replacement")
                    receipt.unlink()
                self.assertFalse(os.path.lexists(receipt))
                self.assertEqual(list(self.root.glob("pstack-worktree-review-*")), [existing])
                self.assertEqual(existing.read_bytes(), before)
        self.review_state("--expect", existing_handle, self.live, "staged.txt")

    def test_undelivered_handle_retires_only_matching_new_receipt(self):
        self.add_worktrees()
        existing_handle = self.review_state(self.live, "staged.txt")["approval"]
        existing = self.root / f"pstack-worktree-review-{existing_handle}"
        before = existing.read_bytes()
        new_handle = "1" * 32 if existing_handle != "1" * 32 else "2" * 32
        receipt = self.root / f"pstack-worktree-review-{new_handle}"
        shutil.rmtree(self.gone)
        program = '''import importlib.util, sys, tempfile
from pathlib import Path

script, handle, replace = sys.argv[1:4]
sys.argv = [script, *sys.argv[4:]]
spec = importlib.util.spec_from_file_location("review_state", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.secrets.token_hex = lambda size: handle
receipt = Path(tempfile.gettempdir()) / module.receipt_name(handle)
output = sys.stdout

class ReceiptDelivery:
    def __init__(self):
        self.checked = False

    def write(self, value):
        return output.write(value)

    def flush(self):
        if not self.checked:
            self.checked = True
            payload = receipt.read_bytes()
            header, digest = payload.split(b"\\0", 1)
            assert header.startswith(b"pstack-worktree-review-v1:") and len(digest) == 32
            if replace == "changed":
                receipt.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
            sys.stderr.write("Synthetic receipt recorded before response flush.\\n")
        output.flush()

sys.stdout = ReceiptDelivery()
module.main()
'''
        for args, change in (((self.live, "staged.txt"), "unchanged"),
                             (("--retained-admin", self.admin, self.root), "unchanged"),
                             ((self.live, "staged.txt"), "changed")):
            with self.subTest(args=args, change=change):
                with subprocess.Popen([sys.executable, "-c", program, STATE_SCRIPT, new_handle, change, *args],
                                      cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                    process.stdout.close()
                    diagnostics = process.stderr.read()
                    self.assertNotEqual(process.wait(), 0)
                self.assertIn(b"Synthetic receipt recorded before response flush.\n", diagnostics)
                self.assertIn(b"Cannot establish review state; hold the worktree.\n", diagnostics)
                self.assert_metadata(diagnostics)
                if change == "changed":
                    self.assertTrue(receipt.is_file())
                    self.review_state("--expect", new_handle, self.live, "staged.txt", expected=1)
                    receipt.unlink()
                self.assertFalse(os.path.lexists(receipt))
                self.assertEqual(list(self.root.glob("pstack-worktree-review-*")), [existing])
                self.assertEqual(existing.read_bytes(), before)
        self.review_state("--expect", existing_handle, self.live, "staged.txt")

    def test_review_receipts_reject_unsafe_paths_and_permissions(self):
        self.add_worktrees()
        handle = self.review_state(self.live, "staged.txt")["approval"]
        receipt = self.root / f"pstack-worktree-review-{handle}"
        info = receipt.lstat()
        self.assertTrue(stat.S_ISREG(info.st_mode))
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
        self.assertEqual(info.st_uid, os.getuid())
        self.review_state("--expect", handle, self.live, "skip.txt", expected=1)
        self.review_state("--expect", "../outside", self.live, "staged.txt", expected=2)
        self.retire_review("../outside", expected=2)

        saved = self.root / "saved-receipt"
        receipt.rename(saved)
        receipt.symlink_to(saved)
        self.review_state("--expect", handle, self.live, "staged.txt", expected=2)
        self.retire_review(handle, expected=2)
        self.assertTrue(receipt.is_symlink())
        self.assertTrue(saved.is_file())
        receipt.unlink()
        saved.rename(receipt)
        receipt.chmod(0o644)
        self.review_state("--expect", handle, self.live, "staged.txt", expected=2)
        self.retire_review(handle, expected=2)
        self.assertTrue(receipt.is_file())
        receipt.chmod(0o600)
        hardlink = self.root / "linked-receipt"
        os.link(receipt, hardlink)
        self.review_state("--expect", handle, self.live, "staged.txt", expected=2)
        self.retire_review(handle, expected=2)
        self.assertTrue(hardlink.is_file())
        hardlink.unlink()

        other_temp = self.root / "other-temp"
        other_temp.mkdir(mode=0o700)
        relocated = other_temp / receipt.name
        receipt.rename(relocated)
        self.env["TMPDIR"] = str(other_temp)
        self.retire_review(handle, expected=2)
        self.assertTrue(relocated.is_file())
        relocated.rename(receipt)
        self.env["TMPDIR"] = str(self.root)

        self.review_state("--expect", handle, self.live, "staged.txt")
        self.retire_review(handle)
        self.assertFalse(receipt.exists())
        self.review_state("--expect", handle, self.live, "staged.txt", expected=2)
        self.retire_review(handle, expected=2)

        receipt.write_bytes(b"unrelated private file")
        receipt.chmod(0o600)
        self.retire_review(handle, expected=2)
        self.assertEqual(receipt.read_bytes(), b"unrelated private file")

        self.env["TMPDIR"] = str(self.repo)
        self.review_state(self.live, "staged.txt", expected=2)
        self.assertFalse(list(self.repo.glob("pstack-worktree-review-*")))
        unsafe = self.root / "unsafe-temp"
        unsafe.mkdir()
        unsafe.chmod(0o777)
        self.env["TMPDIR"] = str(unsafe)
        self.review_state(self.live, "staged.txt", expected=2)

    def test_retire_only_finished_live_and_retained_review_receipts(self):
        self.add_worktrees()
        live_handle = self.review_state(self.live, "staged.txt")["approval"]
        other_handle = self.review_state(self.repo, "staged.txt")["approval"]
        shutil.rmtree(self.gone)
        retained_handle = self.review_state("--retained-admin", self.admin, self.root)["approval"]
        live_receipt = self.root / f"pstack-worktree-review-{live_handle}"
        retained_receipt = self.root / f"pstack-worktree-review-{retained_handle}"
        other_receipt = self.root / f"pstack-worktree-review-{other_handle}"

        self.review_state("--expect", live_handle, self.live, "staged.txt")
        self.git(self.repo, "worktree", "remove", str(self.live))
        self.assertFalse(self.live.exists())
        self.assertTrue(live_receipt.is_file())
        self.retire_review(live_handle)
        self.assertFalse(live_receipt.exists())
        self.assertTrue(retained_receipt.is_file())
        self.assertTrue(other_receipt.is_file())

        self.review_state("--retained-admin", self.admin, "--expect", retained_handle, self.root)
        self.git(self.repo, "worktree", "prune", "--expire=now")
        self.assertFalse(self.admin.exists())
        self.assertTrue(retained_receipt.is_file())
        self.retire_review(retained_handle)
        self.assertFalse(retained_receipt.exists())
        self.assertTrue(other_receipt.is_file())
        self.review_state("--expect", other_handle, self.repo, "staged.txt")

    def test_private_diffs_and_restore_use_literal_paths(self):
        (self.repo / "routes").mkdir()
        selected, sibling = "routes/[id].ts", "routes/i.ts"
        for name in (selected, sibling):
            (self.repo / name).write_bytes(b"base\n")
        self.git(self.repo, "add", "routes")
        self.git(self.repo, "commit", "-qm", "routes")
        self.add_worktrees()
        for checkout in (self.live, self.gone):
            for name in (selected, sibling):
                (checkout / name).write_bytes(self.canary(name + ":staged"))
            self.git(checkout, "add", "routes")
        for name in (selected, sibling):
            (self.live / name).write_bytes(self.canary(name + ":unstaged"))
        shutil.rmtree(self.gone)

        for prefix, layer in (
            (f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --cached", ":staged"),
            (f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --binary", ":unstaged"),
            (f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff", ":staged"),
        ):
            with self.subTest(prefix=prefix):
                patch = self.example(prefix, paths=(selected,))
                self.assertIn(self.canary(selected + layer), patch)
                self.assertNotIn(self.canary(sibling + layer), patch)
        retained_paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status", paths=(selected,))
        self.assertEqual(retained_paths, b"M\0routes/[id].ts\0")
        reviewed = self.review_state(self.live, selected)
        self.review_state("--expect", reviewed["approval"], self.live, selected)
        self.example(f"{LIVE_GIT} --literal-pathspecs restore --staged --worktree", path=selected)
        self.assertEqual((self.live / selected).read_bytes(), b"base\n")
        self.assertEqual(self.git(self.live, "show", f":{selected}"), b"base\n")
        self.assertEqual((self.live / sibling).read_bytes(), self.canary(sibling + ":unstaged"))
        self.assertEqual(self.git(self.live, "show", f":{sibling}"), self.canary(sibling + ":staged"))
        self.git(self.live, "rm", "retained.txt")
        deletion = self.review_state(self.live, "retained.txt")
        self.assertEqual(deletion["worktree"]["git_mode"], "missing")
        self.assertEqual(deletion["index"], [])
        self.review_state("--expect", deletion["approval"], self.live, "retained.txt")
        self.example(f"{LIVE_GIT} --literal-pathspecs restore --staged --worktree", path="retained.txt")
        self.assertEqual((self.live / "retained.txt").read_bytes(), b"base\n")
        self.review_state(self.live, "routes", expected=2)
        (self.live / "routes").rename(self.live / "old-routes")
        (self.live / "routes").symlink_to("old-routes")
        self.review_state(self.live, sibling, expected=2)

    def test_scoped_restore_preserves_unapproved_change_layers(self):
        self.add_worktrees()
        operations = {
            "staged.txt": ("--staged", b"base\n", self.canary("staged.txt:worktree")),
            "unstaged.txt": ("--worktree", self.canary("unstaged.txt:index"), self.canary("unstaged.txt:index")),
            "retained.txt": ("--staged --worktree", b"base\n", b"base\n"),
        }
        for name in operations:
            (self.live / name).write_bytes(self.canary(name + ":index"))
            self.git(self.live, "add", "--", name)
            (self.live / name).write_bytes(self.canary(name + ":worktree"))
        for name, (options, expected_index, expected_worktree) in operations.items():
            with self.subTest(scope=options):
                reviewed = self.review_state(self.live, name)
                self.review_state("--expect", reviewed["approval"], self.live, name)
                self.example(f"{LIVE_GIT} --literal-pathspecs restore {options} --no-recurse-submodules", path=name)
                self.assertEqual(self.git(self.live, "show", f":0:{name}"), expected_index)
                self.assertEqual((self.live / name).read_bytes(), expected_worktree)
                self.assertEqual(self.git(self.live, "show", f"HEAD:{name}"), b"base\n")

    def test_intent_to_add_receipt_rejects_ordinary_staging(self):
        self.add_worktrees()
        path = "empty.txt"
        (self.live / path).touch()
        self.git(self.live, "add", "-N", "--", path)
        self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b" A empty.txt\0")
        entries = self.git(self.live, "ls-files", "--stage", "-v", "-z", "--", path)
        reviewed = self.review_state(self.live, path)
        self.review_state("--expect", reviewed["approval"], self.live, path)

        self.git(self.live, "add", "--", path)
        self.assertEqual((self.live / path).read_bytes(), b"")
        self.assertEqual(self.git(self.live, "ls-files", "--stage", "-v", "-z", "--", path), entries)
        self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"A  empty.txt\0")
        self.review_state("--expect", reviewed["approval"], self.live, path, expected=1)
        fresh = self.review_state(self.live, path)
        self.review_state("--expect", fresh["approval"], self.live, path)

    def test_operator_preservation_saves_staged_version_before_replacing_it(self):
        self.add_worktrees()
        name = "staged.txt"
        staged = self.canary(name + ":index")
        working = self.canary(name + ":working")
        (self.live / name).write_bytes(staged)
        self.git(self.live, "add", "--", name)
        (self.live / name).write_bytes(working)
        self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"MM staged.txt\0")
        self.assertEqual(self.git(self.live, "show", f"HEAD:{name}"), b"base\n")
        reviewed = self.review_state(self.live, name)
        self.review_state("--expect", reviewed["approval"], self.live, name)

        saved = self.root / "preserved-versions"
        saved.mkdir(mode=0o700)
        saved_index = saved / "index-version"
        saved_working = saved / "working-version"
        saved_index.write_bytes(self.example(f"{LIVE_GIT} cat-file blob :0:<path>", path=name))
        saved_working.write_bytes((self.live / name).read_bytes())
        self.assertEqual(saved_index.read_bytes(), staged)
        self.assertEqual(saved_working.read_bytes(), working)

        self.git(self.live, "add", "--", name)
        self.assertEqual(self.git(self.live, "show", f":0:{name}"), working)
        self.assertEqual(saved_index.read_bytes(), staged)
        self.git(self.live, "commit", "-qm", "preserve working version")
        self.assertEqual(self.git(self.live, "show", f"HEAD:{name}"), working)
        self.git(self.repo, "worktree", "remove", str(self.live))
        self.assertEqual(saved_index.read_bytes(), staged)
        self.assertEqual(saved_working.read_bytes(), working)
        self.assertEqual(self.git(self.repo, "show", f"live:{name}"), working)

    def test_operator_preservation_requires_confirmation_after_hooks(self):
        self.add_worktrees()
        name = "staged.txt"
        marker = self.canary(name)
        for checkout in (self.live, self.gone):
            (checkout / name).write_bytes(marker)
        (self.live / "unstaged.txt").write_bytes(self.canary("unstaged.txt"))
        reviewed = self.review_state(self.live, name)
        self.review_state("--expect", reviewed["approval"], self.live, name)
        self.git(self.live, "add", "--", name)
        self.git(self.gone, "add", "--", name)
        self.assertEqual(self.git(self.live, "diff", "--cached", "--name-only"), b"staged.txt\n")

        hooks = self.root / "hooks"
        hooks.mkdir()
        hook = hooks / "pre-commit"
        hook.write_text("#!/bin/sh\ngit show :0:staged.txt >&2\nexit 7\n")
        hook.chmod(0o700)
        self.git(self.repo, "config", "core.hooksPath", str(hooks))
        message = "preserve reviewed change"
        head = self.git(self.live, "rev-parse", "HEAD")
        reviewed = self.review_state(self.live, name)
        self.review_state("--expect", reviewed["approval"], self.live, name)
        private = subprocess.run(["git", "-C", str(self.live), "commit", "-m", message],
                                 env=self.env, capture_output=True)
        self.assertNotEqual(private.returncode, 0)
        self.assertIn(marker, private.stderr)
        self.assertEqual(self.git(self.live, "rev-parse", "HEAD"), head)
        self.assertEqual(self.git(self.live, "show", f":0:{name}"), marker)
        self.assertEqual(self.git(self.live, "show", "HEAD:unstaged.txt"), b"base\n")
        self.assertEqual((self.live / "unstaged.txt").read_bytes(), self.canary("unstaged.txt"))

        replacement = b"hook replacement\n"
        hook.write_text("#!/bin/sh\nprintf '%s\\n' 'hook replacement' > staged.txt\ngit add -- staged.txt\n")
        reviewed = self.review_state(self.gone, name)
        self.review_state("--expect", reviewed["approval"], self.gone, name)
        self.git(self.gone, "commit", "-qm", message)
        self.assertEqual(self.git(self.gone, "show", f"HEAD:{name}"), replacement)
        self.assertEqual(self.git(self.gone, "status", "--porcelain", "-z"), b"")
        self.review_state("--expect", reviewed["approval"], self.gone, name, expected=1)

    def test_agent_mutation_failures_suppress_private_filter_diagnostics(self):
        (self.repo / ".gitattributes").write_text("unstaged.txt filter=review-test\n")
        self.git(self.repo, "add", ".gitattributes")
        self.git(self.repo, "commit", "-qm", "track filter configuration")
        self.add_worktrees()
        marker = self.canary("smudge-diagnostic")
        filter_script = self.root / "failing-smudge"
        filter_script.write_text(f"#!/bin/sh\ncat >/dev/null\nprintf '%s\\n' '{marker.decode()}' >&2\nexit 7\n")
        filter_script.chmod(0o700)
        self.git(self.repo, "config", "filter.review-test.clean", "cat")
        self.git(self.repo, "config", "filter.review-test.smudge", shlex.quote(str(filter_script)))
        self.git(self.repo, "config", "filter.review-test.required", "true")
        handles = {}
        for checkout in (self.live, self.gone):
            (checkout / "unstaged.txt").write_bytes(self.canary("unstaged.txt"))
            self.git(checkout, "update-index", "--skip-worktree", "--", "unstaged.txt")
            self.git(checkout, "update-index", "--assume-unchanged", "--", "unstaged.txt")
            reviewed = self.review_state(checkout, "unstaged.txt")
            self.assertEqual(reviewed["flags"], ["s"])
            handles[checkout] = reviewed["approval"]

        self.review_state("--expect", handles[self.gone], self.gone, "unstaged.txt")
        for option in ("--no-assume-unchanged", "--no-skip-worktree"):
            self.git(self.gone, "update-index", option, "--", "unstaged.txt")
        private = subprocess.run([
            "git", "-C", str(self.gone), "--no-optional-locks", "-c", "core.sparseCheckout=false", "--literal-pathspecs",
            "restore", "--worktree", "--no-recurse-submodules", "--", "unstaged.txt",
        ], cwd=self.root, env=self.env, capture_output=True)
        self.assertNotEqual(private.returncode, 0)
        self.assertIn(marker, private.stderr)
        self.review_state("--expect", handles[self.live], self.live, "unstaged.txt")
        for option in ("--no-assume-unchanged", "--no-skip-worktree"):
            self.example(f"{LIVE_GIT} --literal-pathspecs update-index {option} --", path="unstaged.txt", silent=True)
        flags = f"{LIVE_GIT} --literal-pathspecs ls-files -v -z --"
        self.assertEqual(self.example(flags, path="unstaged.txt"), b"H unstaged.txt\0")
        self.assertEqual(self.example(f"{LIVE_GIT} --literal-pathspecs restore --worktree --no-recurse-submodules",
                                      path="unstaged.txt", expected=private.returncode, silent=True), b"")
        self.assertEqual(self.git(self.live, "show", ":0:unstaged.txt"), b"base\n")
        for option in ("--skip-worktree", "--assume-unchanged"):
            self.example(f"{LIVE_GIT} --literal-pathspecs update-index {option} --", path="unstaged.txt", silent=True)
        self.assertEqual(self.example(flags, path="unstaged.txt"), b"s unstaged.txt\0")

    def test_partial_flag_clear_and_failed_recovery_keep_original_state_visible(self):
        self.add_worktrees()
        name = "skip.txt"
        (self.live / name).write_bytes(self.canary(name))
        self.git(self.live, "update-index", "--skip-worktree", "--", name)
        self.git(self.live, "update-index", "--assume-unchanged", "--", name)
        reviewed = self.review_state(self.live, name)
        self.assertEqual(reviewed["flags"], ["s"])
        self.review_state("--expect", reviewed["approval"], self.live, name)
        flags = f"{LIVE_GIT} --literal-pathspecs ls-files -v -z --"
        self.example(f"{LIVE_GIT} --literal-pathspecs update-index --no-assume-unchanged --", path=name, silent=True)
        self.assertEqual(self.example(flags, path=name), b"S skip.txt\0")
        index = Path(os.fsdecode(self.git(self.live, "rev-parse", "--path-format=absolute", "--git-path", "index").removesuffix(b"\n")))
        lock = index.with_suffix(".lock")
        lock.touch(exist_ok=False)
        try:
            for option in ("--no-skip-worktree", "--skip-worktree", "--assume-unchanged"):
                private = subprocess.run(["git", "-C", str(self.live), "--no-optional-locks", "-c", "core.sparseCheckout=false",
                                          "--literal-pathspecs", "update-index", option, "--", name], env=self.env, capture_output=True)
                if option != "--skip-worktree":
                    self.assertNotEqual(private.returncode, 0)
                self.example(f"{LIVE_GIT} --literal-pathspecs update-index {option} --", path=name, expected=private.returncode, silent=True)
            self.assertEqual(self.example(flags, path=name), b"S skip.txt\0")
            self.review_state("--expect", reviewed["approval"], self.live, name, expected=1)
        finally:
            lock.unlink()
        for option in ("--skip-worktree", "--assume-unchanged"):
            self.example(f"{LIVE_GIT} --literal-pathspecs update-index {option} --", path=name, silent=True)
        self.assertEqual(self.example(flags, path=name), b"s skip.txt\0")
        self.assertEqual((self.live / name).read_bytes(), self.canary(name))
        self.review_state("--expect", reviewed["approval"], self.live, name)

    @unittest.skipUnless(shutil.which("rg") and shutil.which("jq"), "worktree-audit.sh shells out to rg and jq")
    def test_refused_removal_requires_recovery_after_successful_flagged_restore(self):
        self.add_worktrees()
        audit_env = self.audit_environment()
        originals = {"skip.txt": "S", "assume.txt": "h", "staged.txt": "s"}
        reviewed = {}
        for name, flag in originals.items():
            (self.live / name).write_bytes(self.canary(name))
            if flag in ("S", "s"):
                self.git(self.live, "update-index", "--skip-worktree", "--", name)
            if flag.islower():
                self.git(self.live, "update-index", "--assume-unchanged", "--", name)
            review = self.review_state(self.live, name)
            self.assertEqual(review["flags"], [flag])
            reviewed[name] = review["approval"]

        flags = f"{LIVE_GIT} --literal-pathspecs ls-files -v -z --"
        pending = set(reviewed)
        row = self.audit_row(audit_env)
        self.assertEqual((row[3], row[7]), (b"wip:3", b"hold-wip"))
        for name, handle in reviewed.items():
            self.review_state("--expect", handle, self.live, name)
            flag = originals[name]
            if flag.islower():
                self.example(f"{LIVE_GIT} --literal-pathspecs update-index --no-assume-unchanged --", path=name, silent=True)
            if flag in ("S", "s"):
                self.example(f"{LIVE_GIT} --literal-pathspecs update-index --no-skip-worktree --", path=name, silent=True)
            self.example(f"{LIVE_GIT} --literal-pathspecs restore --worktree --no-recurse-submodules", path=name, silent=True)
            self.assertEqual(self.example(flags, path=name), f"H {name}\0".encode())
            self.assertEqual((self.live / name).read_bytes(), b"base\n")
            pending.remove(name)
            row = self.audit_row(audit_env)
            expected = (f"wip:{len(pending)}".encode(), b"hold-wip") if pending else (b"clean", b"safe")
            self.assertEqual((row[3], row[7]), expected)
            inventory = self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>")
            self.assertEqual(json.loads(inventory), [{"path": path, "flag": originals[path]} for path in sorted(pending)])
            self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"")
            for path in sorted(pending):
                self.review_state("--expect", reviewed[path], self.live, path)

        self.assertEqual(self.audit_row(audit_env)[3], b"clean")
        self.git(self.repo, "worktree", "lock", "--reason", "fixture refusal", str(self.live))
        refused = subprocess.run(["git", "-C", self.repo, "worktree", "remove", self.live],
                                 env=self.env, capture_output=True)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(b"locked", refused.stderr)
        self.assertTrue(self.live.is_dir())

        for name, flag in originals.items():
            self.assertEqual(self.example(flags, path=name), f"H {name}\0".encode())
            if flag in ("S", "s"):
                self.example(f"{LIVE_GIT} --literal-pathspecs update-index --skip-worktree --", path=name, silent=True)
            if flag.islower():
                self.example(f"{LIVE_GIT} --literal-pathspecs update-index --assume-unchanged --", path=name, silent=True)
            self.assertEqual(self.example(flags, path=name), f"{flag} {name}\0".encode())
            self.assertEqual((self.live / name).read_bytes(), b"base\n")
            self.assertEqual(self.git(self.live, "show", f":0:{name}"), b"base\n")
        row = self.audit_row(audit_env)
        self.assertEqual((row[3], row[7]), (b"wip:3", b"hold-wip"))

    def test_agent_flag_updates_suppress_failure_diagnostics(self):
        self.add_worktrees()
        for option in ("--no-assume-unchanged", "--no-skip-worktree", "--skip-worktree", "--assume-unchanged"):
            with self.subTest(option=option):
                private = subprocess.run([
                    "git", "-C", str(self.gone), "--no-optional-locks", "-c", "core.sparseCheckout=false", "--literal-pathspecs",
                    "update-index", option, "--", "missing-path.txt",
                ], cwd=self.root, env=self.env, capture_output=True)
                self.assertNotEqual(private.returncode, 0)
                self.assertIn(b"missing-path.txt", private.stderr)
                self.assertEqual(self.example(f"{LIVE_GIT} --literal-pathspecs update-index {option} --", path="missing-path.txt",
                                              expected=private.returncode, silent=True), b"")

    @unittest.skipUnless(shutil.which("rg") and shutil.which("jq"), "worktree-audit.sh shells out to rg and jq")
    def test_kept_directory_with_staged_deletion_requires_current_review_state(self):
        path = "notes/draft.txt"
        (self.repo / "notes").mkdir()
        (self.repo / path).write_bytes(b"base\n")
        self.git(self.repo, "add", "--", path)
        self.git(self.repo, "commit", "-qm", "track draft")
        self.add_worktrees()
        audit_env = self.audit_environment()
        working = self.live / path
        reviewed_bytes = self.canary(path + ":reviewed")
        working.write_bytes(reviewed_bytes)
        self.git(self.live, "rm", "--cached", "--", path)
        row = self.audit_row(audit_env)
        self.assertEqual((row[3], row[7]), (b"wip:1,kept:1", b"hold-wip"))
        reviewed = self.review_state(self.live, path)
        self.assertEqual(reviewed["index"], [])
        check = f"{REVIEW_EXAMPLE} --expect"
        self.assertEqual(json.loads(self.example(check, handle=reviewed["approval"], path=path)), {"status": "match"})
        self.assertEqual(working.read_bytes(), reviewed_bytes)

        changed = self.canary(path + ":new")
        working.write_bytes(changed)
        self.review_state("--expect", reviewed["approval"], self.live, path, expected=1)
        self.assertEqual(self.audit_row(audit_env)[3], b"wip:1,kept:1")
        self.assertEqual(working.read_bytes(), changed)

        self.git(self.live, "commit", "-qm", "record staged deletion")
        row = self.audit_row(audit_env)
        self.assertEqual((row[3], row[7]), (b"kept:1", b"hold-kept"))
        self.review_state("--expect", reviewed["approval"], self.live, path, expected=2)
        self.review_state(self.live, path, expected=2)
        self.assertEqual(working.read_bytes(), changed)

    @unittest.skipUnless(shutil.which("rg") and shutil.which("jq"), "worktree-audit.sh shells out to rg and jq")
    def test_staged_only_restore_can_hide_preserved_ignored_working_file(self):
        (self.repo / ".gitignore").write_text("dist/\n")
        self.git(self.repo, "add", ".gitignore")
        self.git(self.repo, "commit", "-qm", "ignore build output")
        self.add_worktrees()
        audit_env = self.audit_environment()

        path = "dist/preserved.txt"
        file = self.live / path
        file.parent.mkdir()
        file.write_bytes(self.canary(path + ":staged"))
        self.git(self.live, "add", "-f", "--", path)
        preserved = self.canary(path + ":working")
        file.write_bytes(preserved)
        self.assertEqual(self.audit_row(audit_env)[3], b"wip:1")
        reviewed = self.review_state(self.live, path)
        self.review_state("--expect", reviewed["approval"], self.live, path)
        self.example(f"{LIVE_GIT} --literal-pathspecs restore --staged --no-recurse-submodules", path=path)

        row = self.audit_row(audit_env)
        self.assertEqual(row[3], b"clean")
        self.assertEqual(row[7], b"safe")
        self.assertEqual(self.git(self.live, "ls-files", "--stage", "--", path), b"")
        self.assertEqual(self.git(self.live, "check-ignore", "--", path), path.encode() + b"\n")
        self.review_state(self.live, path, expected=2)
        self.assertEqual(file.read_bytes(), preserved)

    @unittest.skipUnless(shutil.which("rg") and shutil.which("jq"), "worktree-audit.sh shells out to rg and jq")
    def test_audit_and_review_preserve_present_skip_flags_in_sparse_checkouts(self):
        for name in ("included/visible.txt", "outside/skip.txt", "outside/absent.txt"):
            file = self.repo / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(b"base\n")
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "tracked cone directories")
        self.add_worktrees()
        sparse_index_checkout = self.root / "sparse-index"
        self.git(self.repo, "worktree", "add", "-qb", "sparse-index", str(sparse_index_checkout))
        audit_env = self.audit_environment()
        cases = ((self.live, None), (self.gone, "--no-sparse-index"), (sparse_index_checkout, "--sparse-index"))
        for checkout, sparse_option in cases:
            with self.subTest(sparse_option=sparse_option):
                self.live = checkout
                present = self.live / "outside/skip.txt"
                absent = self.live / "outside/absent.txt"
                if sparse_option is None:
                    self.git(self.live, "update-index", "--skip-worktree", "--", "outside/skip.txt", "outside/absent.txt")
                    absent.unlink()
                else:
                    self.git(self.live, "sparse-checkout", "set", "--cone", sparse_option, "included")
                    self.assertFalse(present.exists())
                    sparse_listing = self.git(self.live, "--no-optional-locks", "ls-files", "--sparse", "-v", "-z")
                    expected_sparse_entry = b"S outside/\0" if sparse_option == "--sparse-index" else b"S outside/skip.txt\0"
                    self.assertIn(expected_sparse_entry, sparse_listing)
                self.assertFalse(absent.exists())
                index = Path(os.fsdecode(self.git(self.live, "rev-parse", "--path-format=absolute", "--git-path", "index").removesuffix(b"\n")))
                self.assertTrue(index.resolve(strict=True).is_relative_to(self.root))
                original_index = index.read_bytes()
                present.parent.mkdir(exist_ok=True)
                edited = self.canary("outside/skip.txt")
                present.write_bytes(edited)

                row = self.audit_row(audit_env)
                self.assertEqual((row[3], row[7]), (b"wip:1", b"hold-wip"))
                self.assertEqual(index.read_bytes(), original_index)
                flags = self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>")
                self.assertEqual(json.loads(flags), [{"path": "outside/skip.txt", "flag": "S"}])
                raw_flags = self.git(self.live, "--no-optional-locks", "-c", "core.sparseCheckout=false", "ls-files", "-v", "-z")
                self.assertIn(b"S outside/skip.txt\0", raw_flags)
                self.assertIn(b"S outside/absent.txt\0", raw_flags)
                self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"")
                state = self.review_state(self.live, "outside/skip.txt")
                self.assertEqual(state["flags"], ["S"])
                self.assertEqual(state["worktree"]["git_mode"], "100644")
                self.assertEqual(self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --cached"), b"")
                self.assertEqual(self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --binary"), b"")
                index_content, diff = self.flagged_diff("outside/skip.txt")
                self.assertEqual(index_content, b"base\n")
                self.assertIn(edited, diff)
                self.review_state("--expect", state["approval"], self.live, "outside/skip.txt")
                self.assertEqual(index.read_bytes(), original_index)
                repeated = self.audit_row(audit_env)
                self.assertEqual((repeated[3], repeated[7]), (b"wip:1", b"hold-wip"))
                self.assertEqual(index.read_bytes(), original_index)
                self.assertEqual(self.example(f"{REVIEW_EXAMPLE} --flagged -- <wt>"), flags)
                self.assertEqual(present.read_bytes(), edited)
                self.assertFalse(absent.exists())
                if sparse_option is not None:
                    self.assertEqual(self.git(self.live, "config", "--bool", "--get", "core.sparseCheckout"), b"true\n")
                    self.assertEqual(self.git(self.live, "config", "--bool", "--default", "false", "--get", "index.sparse"), b"true\n" if sparse_option == "--sparse-index" else b"false\n")
                if sparse_option == "--sparse-index":
                    self.admin = index.parent
                    self.live.rename(self.root / "moved-sparse-checkout")
                    retained = self.review_state("--retained-admin", self.admin, self.root)
                    self.assertEqual(set(retained), {"status", "approval"})
                    retained_flags = self.git(self.root, f"--git-dir={self.admin}", f"--work-tree={self.root}",
                                              "--no-optional-locks", "-c", "core.sparseCheckout=false", "ls-files", "-v", "-z")
                    self.assertEqual(retained_flags, raw_flags)
                    self.review_state("--expect", retained["approval"], "--retained-admin", self.admin, self.root)
                    self.assertEqual(self.example(f"{RETAINED_GIT} diff --cached --quiet"), b"")
                    self.assertEqual(index.read_bytes(), original_index)

    def test_flagged_review_selects_literal_stage_zero_paths(self):
        regular_paths = ("0:notes", ":0:notes")
        link_paths = ("0:link", ":0:link")
        (self.repo / "notes").write_bytes(self.canary("0:notes:new"))
        (self.repo / "link").symlink_to(self.canary("0:link:new").decode())
        for name in regular_paths:
            (self.repo / name).write_bytes(self.canary(name + ":old"))
        for name in link_paths:
            (self.repo / name).symlink_to(self.canary(name + ":old").decode())
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "selector-like names")
        self.add_worktrees()
        self.git(self.live, "--literal-pathspecs", "update-index", "--assume-unchanged", "--", *regular_paths)
        self.git(self.live, "--literal-pathspecs", "update-index", "--skip-worktree", "--", *link_paths)
        for name in regular_paths:
            with self.subTest(path=name):
                (self.live / name).write_bytes(self.canary(name + ":new"))
                self.review_state(self.live, name)
                index, diff = self.flagged_diff(name)
                self.assertEqual(index, self.canary(name + ":old"))
                self.assertIn(self.canary(name + ":new"), diff)
        for name in link_paths:
            with self.subTest(path=name):
                (self.live / name).unlink()
                (self.live / name).symlink_to(self.canary(name + ":new").decode())
                self.review_state(self.live, name)
                index = self.example(f"{LIVE_GIT} cat-file blob :0:<path>", path=name)
                self.assertEqual(index, self.canary(name + ":old"))
                self.assertEqual(os.fsencode(os.readlink(self.live / name)), self.canary(name + ":new"))
        self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"")

    def test_review_helper_preserves_config_isolation_without_git_redirects(self):
        self.add_worktrees()
        shutil.rmtree(self.gone)
        locations = ((self.live, "staged.txt"), ("--retained-admin", self.admin, self.root))
        invalid_config = self.root / "invalid-config"
        invalid_config.write_text("[invalid\n")
        self.env["GIT_CONFIG_SYSTEM"] = str(invalid_config)
        handles = [self.review_state(*args)["approval"] for args in locations]
        self.env["GIT_CONFIG_NOSYSTEM"] = "0"
        for args in locations:
            self.review_state(*args, expected=2)
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"
        self.env["GIT_CONFIG_GLOBAL"] = str(invalid_config)
        for args in locations:
            self.review_state(*args, expected=2)
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull
        self.env.update({
            "GIT_DIR": str(self.root / "wrong-git-dir"),
            "GIT_WORK_TREE": str(self.root / "wrong-worktree"),
            "GIT_INDEX_FILE": str(self.root / "wrong-index"),
            "GIT_OBJECT_DIRECTORY": str(self.root / "wrong-objects"),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(self.root / "wrong-alternates"),
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "core.bare",
            "GIT_CONFIG_VALUE_0": "true",
        })
        for args, handle in zip(locations, handles):
            self.review_state("--expect", handle, *args)

    def test_review_fingerprint_rejects_new_live_and_retained_edits(self):
        self.add_worktrees()
        (self.live / "unstaged.txt").write_bytes(self.canary("unstaged.txt"))
        (self.gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        self.git(self.gone, "add", "retained.txt")
        shutil.rmtree(self.gone)
        retained = ("--retained-admin", self.admin, self.root)

        live_handle = self.review_state(self.live, "unstaged.txt")["approval"]
        retained_handle = self.review_state(*retained)["approval"]
        self.review_state("--expect", live_handle, self.live, "unstaged.txt")
        self.review_state("--expect", retained_handle, *retained)
        newer = self.canary("unstaged.txt:new")
        (self.live / "unstaged.txt").write_bytes(newer)
        self.review_state("--expect", live_handle, self.live, "unstaged.txt", expected=1)
        self.assertEqual((self.live / "unstaged.txt").read_bytes(), newer)

        staged_handle = self.review_state(self.live, "unstaged.txt")["approval"]
        self.retire_review(live_handle)
        self.review_state("--expect", live_handle, self.live, "unstaged.txt", expected=2)
        self.review_state("--expect", staged_handle, self.live, "unstaged.txt")
        self.git(self.live, "add", "unstaged.txt")
        self.review_state("--expect", staged_handle, self.live, "unstaged.txt", expected=1)
        self.assertEqual(self.git(self.live, "show", ":unstaged.txt"), newer)
        before_commit = self.review_state(self.live, "unstaged.txt")["approval"]
        self.git(self.live, "commit", "-qm", "keep newer edit")
        self.review_state("--expect", before_commit, self.live, "unstaged.txt", expected=1)
        blob = self.git(self.repo, "hash-object", "-w", "--stdin", input=self.canary("retained.txt:new")).strip().decode()
        self.git(self.root, f"--git-dir={self.admin}", f"--work-tree={self.root}", "update-index", "--cacheinfo", f"100644,{blob},retained.txt")
        self.review_state("--expect", retained_handle, *retained, expected=1)
        self.assertIn(self.canary("retained.txt:new"), self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff"))
        updated = self.review_state(*retained)["approval"]
        self.review_state("--expect", updated, *retained)
        (self.admin / "index").unlink()
        self.review_state(*retained, expected=2)


if __name__ == "__main__":
    unittest.main()
