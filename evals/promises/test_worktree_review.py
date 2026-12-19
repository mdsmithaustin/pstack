import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLAYBOOK = Path(__file__).resolve().parents[2] / "skills/poteto-mode/playbooks/worktree-cleanup.md"
STATE_SCRIPT = PLAYBOOK.parent.parent / "scripts/worktree-review-state.py"
AUDIT_SCRIPT = PLAYBOOK.parent.parent / "scripts/worktree-audit.sh"
LIVE_GIT = "git -C <wt> --no-optional-locks -c core.sparseCheckout=false"
RETAINED_GIT = "git --git-dir=<admin> --work-tree=<safe-existing-directory> --no-optional-locks -c core.sparseCheckout=false"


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

    def example(self, prefix, *, expected=0, stage="", path="", paths=()):
        template = next(example for example in self.examples if example.startswith(prefix))
        arguments = [
            arg.replace("<wt>", str(self.live))
            .replace("<admin>", str(self.admin))
            .replace("<safe-existing-directory>", str(self.root))
            .replace("<stage>", str(stage))
            .replace("<path>", path)
            for arg in template.split()
        ]
        result = subprocess.run(arguments + list(paths), cwd=self.root, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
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
        return json.loads(result.stdout)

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
        self.examples += self.examples
        self.add_worktrees()
        self.git(self.live, "update-index", "--skip-worktree", "skip.txt")
        self.git(self.live, "update-index", "--assume-unchanged", "assume.txt")
        for name in self.paths[:-1]:
            (self.live / name).write_bytes(self.canary(name) + b"\n")
        self.git(self.live, "add", "staged.txt")
        status = self.example(f"{LIVE_GIT} status --porcelain -z")
        flags = self.example(f"{LIVE_GIT} ls-files -v -z")
        self.assertEqual(set(status.split(b"\0")) - {b""}, {b" M unstaged.txt", b"M  staged.txt"})
        self.assertIn(b"S skip.txt\0", flags)
        self.assertIn(b"h assume.txt\0", flags)
        self.assert_metadata(status + flags)
        reviewed = {name: self.review_state(self.live, name)["fingerprint"] for name in self.paths[:-1]}

        staged = self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --cached")
        unstaged = self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --binary")
        self.assertIn(self.canary("staged.txt"), staged)
        self.assertIn(self.canary("unstaged.txt"), unstaged)
        for name in ("skip.txt", "assume.txt"):
            with self.subTest(name=name):
                index, diff = self.flagged_diff(name)
                self.assertEqual(index, b"base\n")
                self.assertIn(self.canary(name), diff)
        self.assertEqual(self.example(f"{LIVE_GIT} ls-files -v -z"), flags)
        for name, fingerprint in reviewed.items():
            self.review_state("--expect", fingerprint, self.live, name)

    def test_retained_metadata_quiet_status_and_private_review(self):
        self.add_worktrees()
        (self.gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        self.git(self.gone, "add", "retained.txt")
        shutil.rmtree(self.gone)
        index = self.example(f"{RETAINED_GIT} ls-files --stage -z")
        paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status")
        self.assertTrue((self.admin / "index").is_file())
        self.assertIn(b"retained.txt\0", index)
        self.assertEqual(paths, b"M\0retained.txt\0")
        quiet = f"{RETAINED_GIT} diff --cached --quiet"
        self.assertEqual(self.example(quiet, expected=1), b"")
        self.assert_metadata(index + paths)
        patch = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff")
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

        status = self.example(f"{LIVE_GIT} status --porcelain -z")
        live_stages = self.example(f"{LIVE_GIT} ls-files --unmerged -z")
        retained_stages = self.example(f"{RETAINED_GIT} ls-files --stage -z")
        self.assertEqual(set(status.split(b"\0")) - {b""}, {b"UU staged.txt", b"DU retained.txt"})
        self.assertEqual(set(live_stages.split(b"\0")) - {b""}, stage_records)
        retained_conflicts = {
            record for record in retained_stages.split(b"\0")
            if record and record.split(b"\t")[0].split()[-1] != b"0"
        }
        self.assertEqual(retained_conflicts, stage_records)
        retained_paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status")
        self.assertEqual(retained_paths, b"U\0retained.txt\0U\0staged.txt\0")
        self.assertEqual(self.example(f"{RETAINED_GIT} diff --cached --quiet", expected=1), b"")
        self.assert_metadata(status + live_stages + retained_stages + retained_paths)

        for name, stages in conflicts.items():
            state = self.review_state(self.live, name)
            self.assertEqual({int(entry.split()[-1]) for entry in state["index"]}, set(stages))
        retained_state = self.review_state("--retained-admin", self.admin, self.root)
        self.review_state("--retained-admin", self.admin, "--expect", retained_state["fingerprint"], self.root)

        for prefix in (f"{LIVE_GIT} cat-file blob :<stage>:<path>", f"{RETAINED_GIT} cat-file blob :<stage>:<path>"):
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

        status = self.example(f"{LIVE_GIT} status --porcelain -z")
        paths = self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --name-status")
        self.assertEqual(status, b"MM module\0")
        self.assertEqual(paths, b"M\0module\0")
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
        self.assertEqual(mode["index"][0].split()[0], "100644")
        self.assertEqual(mode["worktree"]["git_mode"], "100755")
        self.assertEqual(mode["worktree"]["digest"], hashlib.sha256(b"base\n").hexdigest())
        self.assertEqual(replacement["index"][0].split()[0], "120000")
        self.assertEqual(replacement["worktree"]["git_mode"], "100644")
        self.assertEqual(replacement["worktree"]["digest"], hashlib.sha256(link_target.encode()).hexdigest())
        self.assertEqual(original_link["worktree"]["git_mode"], "120000")
        self.assertEqual(original_link["worktree"]["digest"], replacement["worktree"]["digest"])
        for name, original in (("assume.txt", original_mode), ("skip.txt", original_link)):
            self.review_state("--expect", original["fingerprint"], self.live, name, expected=1)
        flags = self.example(f"{LIVE_GIT} ls-files -v -z")
        self.assertIn(b"S skip.txt\0", flags)
        self.assertIn(b"h assume.txt\0", flags)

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
        self.review_state("--expect", reviewed["fingerprint"], self.live, selected)
        self.example(f"{LIVE_GIT} --literal-pathspecs restore --staged --worktree", path=selected)
        self.assertEqual((self.live / selected).read_bytes(), b"base\n")
        self.assertEqual(self.git(self.live, "show", f":{selected}"), b"base\n")
        self.assertEqual((self.live / sibling).read_bytes(), self.canary(sibling + ":unstaged"))
        self.assertEqual(self.git(self.live, "show", f":{sibling}"), self.canary(sibling + ":staged"))
        self.git(self.live, "rm", "retained.txt")
        deletion = self.review_state(self.live, "retained.txt")
        self.assertEqual(deletion["worktree"]["git_mode"], "missing")
        self.assertEqual(deletion["index"], [])
        self.review_state("--expect", deletion["fingerprint"], self.live, "retained.txt")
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
                self.review_state("--expect", reviewed["fingerprint"], self.live, name)
                self.example(f"{LIVE_GIT} --literal-pathspecs restore {options} --no-recurse-submodules", path=name)
                self.assertEqual(self.git(self.live, "show", f":0:{name}"), expected_index)
                self.assertEqual((self.live / name).read_bytes(), expected_worktree)
                self.assertEqual(self.git(self.live, "show", f"HEAD:{name}"), b"base\n")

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
        self.review_state("--expect", reviewed["fingerprint"], self.live, path)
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
                flags = self.example(f"{LIVE_GIT} ls-files -v -z")
                self.assertIn(b"S outside/skip.txt\0", flags)
                self.assertIn(b"S outside/absent.txt\0", flags)
                self.assertEqual(self.example(f"{LIVE_GIT} status --porcelain -z"), b"")
                state = self.review_state(self.live, "outside/skip.txt")
                self.assertEqual(state["flags"], ["S"])
                self.assertEqual(state["worktree"]["digest"], hashlib.sha256(edited).hexdigest())
                self.assertEqual(self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --cached"), b"")
                self.assertEqual(self.example(f"{LIVE_GIT} --literal-pathspecs diff --no-ext-diff --no-textconv --binary"), b"")
                index_content, diff = self.flagged_diff("outside/skip.txt")
                self.assertEqual(index_content, b"base\n")
                self.assertIn(edited, diff)
                self.review_state("--expect", state["fingerprint"], self.live, "outside/skip.txt")
                self.assertEqual(index.read_bytes(), original_index)
                repeated = self.audit_row(audit_env)
                self.assertEqual((repeated[3], repeated[7]), (b"wip:1", b"hold-wip"))
                self.assertEqual(index.read_bytes(), original_index)
                self.assertEqual(self.example(f"{LIVE_GIT} ls-files -v -z"), flags)
                self.assertEqual(present.read_bytes(), edited)
                self.assertFalse(absent.exists())
                if sparse_option is not None:
                    self.assertEqual(self.git(self.live, "config", "--bool", "--get", "core.sparseCheckout"), b"true\n")
                    self.assertEqual(self.git(self.live, "config", "--bool", "--default", "false", "--get", "index.sparse"), b"true\n" if sparse_option == "--sparse-index" else b"false\n")
                if sparse_option == "--sparse-index":
                    self.admin = index.parent
                    self.live.rename(self.root / "moved-sparse-checkout")
                    retained = self.review_state("--retained-admin", self.admin, self.root)
                    self.assertEqual(retained["flags"], hashlib.sha256(flags).hexdigest())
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
        fingerprints = [self.review_state(*args)["fingerprint"] for args in locations]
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
        for args, fingerprint in zip(locations, fingerprints):
            self.review_state("--expect", fingerprint, *args)

    def test_review_fingerprint_rejects_new_live_and_retained_edits(self):
        self.add_worktrees()
        (self.live / "unstaged.txt").write_bytes(self.canary("unstaged.txt"))
        (self.gone / "retained.txt").write_bytes(self.canary("retained.txt"))
        self.git(self.gone, "add", "retained.txt")
        shutil.rmtree(self.gone)
        retained = ("--retained-admin", self.admin, self.root)

        live_fingerprint = self.review_state(self.live, "unstaged.txt")["fingerprint"]
        retained_fingerprint = self.review_state(*retained)["fingerprint"]
        self.review_state("--expect", live_fingerprint, self.live, "unstaged.txt")
        self.review_state("--expect", retained_fingerprint, *retained)
        newer = self.canary("unstaged.txt:new")
        (self.live / "unstaged.txt").write_bytes(newer)
        self.review_state("--expect", live_fingerprint, self.live, "unstaged.txt", expected=1)
        self.assertEqual((self.live / "unstaged.txt").read_bytes(), newer)

        staged_fingerprint = self.review_state(self.live, "unstaged.txt")["fingerprint"]
        self.git(self.live, "add", "unstaged.txt")
        self.review_state("--expect", staged_fingerprint, self.live, "unstaged.txt", expected=1)
        self.assertEqual(self.git(self.live, "show", ":unstaged.txt"), newer)
        before_commit = self.review_state(self.live, "unstaged.txt")["fingerprint"]
        self.git(self.live, "commit", "-qm", "keep newer edit")
        self.review_state("--expect", before_commit, self.live, "unstaged.txt", expected=1)
        blob = self.git(self.repo, "hash-object", "-w", "--stdin", input=self.canary("retained.txt:new")).strip().decode()
        self.git(self.root, f"--git-dir={self.admin}", f"--work-tree={self.root}", "update-index", "--cacheinfo", f"100644,{blob},retained.txt")
        self.review_state("--expect", retained_fingerprint, *retained, expected=1)
        self.assertIn(self.canary("retained.txt:new"), self.example(f"{RETAINED_GIT} --literal-pathspecs diff --cached --no-ext-diff"))
        updated = self.review_state(*retained)["fingerprint"]
        self.review_state("--expect", updated, *retained)
        (self.admin / "index").unlink()
        self.review_state(*retained, expected=2)


if __name__ == "__main__":
    unittest.main()
