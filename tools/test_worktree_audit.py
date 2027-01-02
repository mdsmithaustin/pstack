#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import socketserver
import ssl
import threading
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills/poteto-mode/scripts/worktree-audit.sh"


def _have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def failing_origin_cli(directory: Path) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    stub = directory / "origin"
    stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    stub.chmod(0o755)
    return str(directory)


@unittest.skipUnless(_have("rg"), "worktree-audit.sh shells out to rg to read transcripts")
@unittest.skipUnless(_have("jq"), "worktree-audit.sh shells out to jq to read PR state")
class WorktreeAuditTranscriptSlugTest(unittest.TestCase):
    def test_last_chat_found_for_repo_path_with_dot_and_underscore(self):
        with tempfile.TemporaryDirectory(prefix="pstack-worktree-audit-") as tmp_raw:
            tmp = Path(tmp_raw).resolve()
            home = tmp / "home"
            home.mkdir()
            repo = tmp / "my_repo.v2"
            repo.mkdir()

            env = dict(os.environ)
            env.pop("CODEX_HOME", None)
            env["HOME"] = str(home)
            env["GIT_AUTHOR_NAME"] = "pstack-test"
            env["GIT_AUTHOR_EMAIL"] = "pstack-test@example.com"
            env["GIT_COMMITTER_NAME"] = "pstack-test"
            env["GIT_COMMITTER_EMAIL"] = "pstack-test@example.com"
            env["PATH"] = f"{failing_origin_cli(tmp / 'failing-origin')}:{env['PATH']}"

            def git(*args: str, cwd: Path = repo) -> None:
                subprocess.run(
                    ["git", *args], cwd=cwd, env=env, check=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )

            git("init", "-q", "-b", "main")
            (repo / "README.md").write_text("repro\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-q", "-m", "init")

            origin = tmp / "origin.git"
            git("init", "-q", "--bare", str(origin))
            git("remote", "add", "origin", str(origin))
            git("push", "-q", "origin", "main")
            git("fetch", "-q", "origin")

            worktree = tmp / "my_repo.v2-wt"
            git("worktree", "add", "-q", "-b", "wt-branch", str(worktree))

            main_wt = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"], cwd=repo, env=env,
                check=True, stdout=subprocess.PIPE, text=True,
            ).stdout.strip()

            slug = re.sub(r"[^a-zA-Z0-9]", "-", main_wt)
            project_dir = home / ".claude" / "projects" / slug
            project_dir.mkdir(parents=True)
            transcript = project_dir / "s.jsonl"
            transcript.write_text(json.dumps({"cwd": f"{worktree}/"}) + "\n", encoding="utf-8")

            result = subprocess.run(
                ["bash", str(SCRIPT)], cwd=repo, env=env,
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )

            lines = [line for line in result.stdout.splitlines() if line.strip()]
            base, header, *rows = lines
            self.assertEqual(base, "# base: origin/main")
            self.assertEqual(header.split("\t")[6:8], ["LAST_CHAT", "BUCKET"])
            row = next(r for r in rows if r.endswith(str(worktree)))
            fields = row.split("\t")
            self.assertEqual(fields[6], date.today().strftime("%Y-%m-%d"))
            self.assertEqual(fields[7], "verify-recent-chat")



class WorktreeAuditBaseTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pstack-worktree-audit-base-")
        self.tmp = Path(self._tmp.name).resolve()
        self.env = dict(os.environ, HOME=str(self.tmp / "home"),
                        GIT_AUTHOR_NAME="pstack-test", GIT_AUTHOR_EMAIL="pstack-test@example.com",
                        GIT_COMMITTER_NAME="pstack-test", GIT_COMMITTER_EMAIL="pstack-test@example.com")
        self.env.pop("CODEX_HOME", None)
        self.env["PATH"] = f"{failing_origin_cli(self.tmp / 'failing-origin')}:{self.env['PATH']}"
        (self.tmp / "home").mkdir()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def audit(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.repo, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def init(self, branch: str) -> None:
        self.git("init", "-q", "-b", branch)
        (self.repo / "README.md").write_text("repro\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "init")

    def test_no_remote_base_exits_1(self):
        self.init("main")
        result = self.audit()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no base ref", result.stderr)

    def test_unknown_option_exits_2(self):
        self.init("main")
        self.assertEqual(self.audit("--bogus").returncode, 2)

    @unittest.skipUnless(_have("rg") and _have("jq"), "worktree-audit.sh shells out to rg and jq")
    def test_master_default_branch_reports_merged(self):
        self.init("master")
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        worktree = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "done", str(worktree))
        self.git("push", "-q", "origin", "master")
        self.git("fetch", "-q", "origin")
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(lines[0], "# base: origin/master")
        row = next(r for r in lines[2:] if r.endswith(str(worktree)))
        self.assertEqual(row.split("\t")[2], "YES")


@unittest.skipUnless(_have("rg") and _have("jq"), "worktree-audit.sh shells out to rg and jq")
class WorktreeAuditKeptPathsTest(WorktreeAuditBaseTest):
    def test_trails_and_notes_hold_while_build_caches_stay_safe(self):
        self.init("master")
        (self.repo / ".gitignore").write_text(".audit/\nnode_modules/\n", encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "ignore")
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "master")
        self.git("fetch", "-q", "origin")

        def add(name: str) -> Path:
            path = self.tmp / name
            self.git("worktree", "add", "-q", "-b", name.replace(" ", "-"), str(path), "master")
            return path

        trail = add("wt-trail")
        (trail / ".audit").mkdir()
        (trail / ".audit" / "decisions.tsv").write_text("ts\tphase\n", encoding="utf-8")
        notes = add("wt-notes")
        (notes / "notes.md").write_text("findings\n", encoding="utf-8")
        cache = add("wt-cache")
        (cache / "node_modules").mkdir()
        (cache / "node_modules" / "dep.js").write_text("x\n", encoding="utf-8")
        spaced = add("wt with space")
        self.git("config", "status.showUntrackedFiles", "no")

        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(lines[0], "# base: origin/master")
        rows = {Path(f[8]).name: (f[3], f[7]) for f in (line.split("\t") for line in lines[2:] if not line.startswith("#"))}
        self.assertEqual(rows, {
            "wt-trail": ("kept:1", "hold-kept"),
            "wt-notes": ("kept:1", "hold-kept"),
            "wt-cache": ("clean", "safe"),
            "wt with space": ("clean", "safe"),
        }, result.stdout)
        kept = sorted(line for line in lines if line.startswith("# kept: "))
        self.assertEqual(kept, [f"# kept: {notes}/notes.md", f"# kept: {trail}/.audit/"], result.stdout)
        self.assertEqual((trail / ".audit" / "decisions.tsv").read_text(encoding="utf-8"), "ts\tphase\n")
        self.assertTrue(spaced.is_dir())

    def merged_worktree(self, name: str) -> Path:
        self.init("main")
        (self.repo / ".gitignore").write_text(".audit/\n", encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "ignore")
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        path = self.tmp / name
        self.git("worktree", "add", "-q", "-b", name, str(path), "main")
        return path

    def row(self, worktree: Path) -> tuple[str, str]:
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        fields = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(f"\t{worktree}"))
        return fields[3], fields[7]

    def test_untracked_file_in_a_cache_named_dir_is_kept(self):
        worktree = self.merged_worktree("wt-dist")
        (worktree / "dist").mkdir()
        (worktree / "dist" / "important.txt").write_text("keep\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("kept:1", "hold-kept"))

    def test_ignored_file_in_a_non_ignored_cache_named_dir_is_kept(self):
        worktree = self.merged_worktree("wt-ignored-dist")
        (self.repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "ignore logs")
        self.git("-C", str(worktree), "merge", "-q", "--ff-only", "main")
        self.git("push", "-q", "origin", "main")
        (worktree / "dist").mkdir()
        (worktree / "dist" / "run.log").write_text("trail\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("kept:1", "hold-kept"))

    def test_untracked_file_in_an_ignored_submodule_is_held(self):
        sub = self.tmp / "sub"
        sub.mkdir()
        for args in (("init", "-q", "-b", "main"), ("commit", "-q", "--allow-empty", "-m", "sub")):
            subprocess.run(["git", *args], cwd=sub, env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.init("main")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")
        self.git("config", "-f", ".gitmodules", "submodule.sub.ignore", "all")
        self.git("add", ".gitmodules")
        self.git("commit", "-q", "-m", "submodule")
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        worktree = self.tmp / "wt-sub"
        self.git("worktree", "add", "-q", "-b", "wt-sub", str(worktree), "main")
        subprocess.run(["git", "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init"], cwd=worktree,
                       env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (worktree / "sub" / "notes.txt").write_text("trail\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("wip:1,kept:1", "hold-wip"))

    def test_ignored_trail_in_a_clean_populated_submodule_is_kept(self):
        sub = self.tmp / "sub"
        sub.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=sub, env=self.env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (sub / ".gitignore").write_text(".audit/\n", encoding="utf-8")
        for args in (("add", ".gitignore"), ("commit", "-q", "-m", "ignore trail")):
            subprocess.run(["git", *args], cwd=sub, env=self.env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.init("main")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")
        self.git("config", "-f", ".gitmodules", "submodule.sub.ignore", "all")
        self.git("add", ".gitmodules")
        self.git("commit", "-q", "-m", "submodule")
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        worktree = self.tmp / "wt-sub-trail"
        self.git("worktree", "add", "-q", "-b", "wt-sub-trail", str(worktree), "main")
        subprocess.run(["git", "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init"], cwd=worktree,
                       env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (worktree / "sub" / ".audit").mkdir()
        trail = worktree / "sub" / ".audit" / "d.tsv"
        trail.write_text("trail\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("kept:1", "hold-kept"))
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"# kept: {worktree}/sub/", result.stdout.splitlines())
        self.assertEqual(trail.read_text(encoding="utf-8"), "trail\n")

    def test_ignored_trail_in_a_gitlink_without_gitmodules_is_kept(self):
        sub = self.tmp / "sub"
        sub.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=sub, env=self.env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (sub / ".gitignore").write_text(".audit/\n", encoding="utf-8")
        for args in (("add", ".gitignore"), ("commit", "-q", "-m", "ignore trail")):
            subprocess.run(["git", *args], cwd=sub, env=self.env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        sub_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=sub, env=self.env, check=True,
                                  stdout=subprocess.PIPE, text=True).stdout.strip()
        worktree = self.merged_worktree("wt-gitlink")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{sub_head},sub")
        self.git("commit", "-q", "-m", "gitlink without gitmodules")
        self.git("-C", str(worktree), "merge", "-q", "--ff-only", "main")
        self.git("push", "-q", "origin", "main")
        self.git("clone", "-q", str(sub), str(worktree / "sub"))
        (worktree / "sub" / ".audit").mkdir()
        (worktree / "sub" / ".audit" / "d.tsv").write_text("trail\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("kept:1", "hold-kept"))

    def test_untracked_nested_checkout_is_counted_once(self):
        worktree = self.merged_worktree("wt-scratch")
        scratch = worktree / "scratch"
        scratch.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=scratch, env=self.env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (scratch / "notes.txt").write_text("trail\n", encoding="utf-8")
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        fields = next(line.split("\t") for line in lines if line.endswith(f"\t{worktree}"))
        self.assertEqual((fields[3], fields[7]), ("kept:1", "hold-kept"))
        self.assertEqual(lines.count(f"# kept: {worktree}/scratch/"), 1, result.stdout)

    def test_untracked_parent_covers_a_nested_checkout(self):
        worktree = self.merged_worktree("wt-notes")
        nested = worktree / "notes" / "repo"
        nested.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=nested, env=self.env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        (nested / "notes.txt").write_text("trail\n", encoding="utf-8")
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        fields = next(line.split("\t") for line in lines if line.endswith(f"\t{worktree}"))
        self.assertEqual((fields[3], fields[7]), ("kept:1", "hold-kept"))
        self.assertEqual([line for line in lines if line.startswith("# kept: ")],
                         [f"# kept: {worktree}/notes/"], result.stdout)

    def test_nested_checkout_in_an_ignored_build_cache_is_kept(self):
        worktree = self.merged_worktree("wt-venv")
        (self.repo / ".gitignore").write_text(".audit/\n.venv/\n", encoding="utf-8")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "ignore virtualenv")
        self.git("-C", str(worktree), "merge", "-q", "--ff-only", "main")
        self.git("push", "-q", "origin", "main")
        nested = worktree / ".venv" / "src" / "pkg"
        nested.mkdir(parents=True)
        (nested / "package.py").write_text("pass\n", encoding="utf-8")
        for args in (("init", "-q", "-b", "main"), ("add", "package.py"), ("commit", "-q", "-m", "unpushed")):
            subprocess.run(["git", *args], cwd=nested, env=self.env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        result = self.audit()
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        fields = next(line.split("\t") for line in lines if line.endswith(f"\t{worktree}"))
        self.assertEqual((fields[3], fields[7]), ("kept:1", "hold-kept"))
        self.assertEqual([line for line in lines if line.startswith("# kept: ")],
                         [f"# kept: {worktree}/.venv/src/pkg/"], result.stdout)

    def test_skip_worktree_edit_is_wip(self):
        worktree = self.merged_worktree("wt-skip")
        (worktree / "README.md").write_text("local secret\n", encoding="utf-8")
        self.git("-C", str(worktree), "update-index", "--skip-worktree", "README.md")
        self.assertEqual(self.row(worktree), ("wip:1", "hold-wip"))

    def test_assume_unchanged_edit_is_wip(self):
        worktree = self.merged_worktree("wt-assume")
        (worktree / "README.md").write_text("local edit\n", encoding="utf-8")
        self.git("-C", str(worktree), "update-index", "--assume-unchanged", "README.md")
        self.assertEqual(self.row(worktree), ("wip:1", "hold-wip"))

    def test_recent_chat_found_for_worktree_path_with_regex_characters(self):
        self.merged_worktree("wt-plain")
        worktree = self.tmp / "wt (a) [b]+"
        self.git("worktree", "add", "-q", "-b", "wt-regex", str(worktree), "main")
        slug = re.sub(r"[^a-zA-Z0-9]", "-", str(self.repo))
        transcripts = self.tmp / "home" / ".claude" / "projects" / slug
        transcripts.mkdir(parents=True)
        (transcripts / "s.jsonl").write_text(json.dumps({"cwd": f"{worktree}/"}) + "\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("clean", "verify-recent-chat"))

    def test_recent_chat_found_when_transcript_spells_the_path_in_lowercase(self):
        self.merged_worktree("wt-plain")
        worktree = self.tmp / "WT-Case"
        self.git("worktree", "add", "-q", "-b", "wt-case", str(worktree), "main")
        slug = re.sub(r"[^a-zA-Z0-9]", "-", str(self.repo))
        transcripts = self.tmp / "home" / ".claude" / "projects" / slug
        transcripts.mkdir(parents=True)
        (transcripts / "s.jsonl").write_text(json.dumps({"cwd": f"{str(worktree).lower()}/"}) + "\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("clean", "verify-recent-chat"))

    def test_recent_chat_found_in_a_private_codex_home(self):
        worktree = self.merged_worktree("wt-codex")
        codex_home = self.tmp / "wrapper-codex-home"
        self.env["CODEX_HOME"] = str(codex_home)
        transcripts = codex_home / "sessions" / "2026" / "10" / "22"
        transcripts.mkdir(parents=True)
        (transcripts / "rollout-s.jsonl").write_text(json.dumps({"cwd": f"{worktree}/"}) + "\n", encoding="utf-8")
        self.assertEqual(self.row(worktree), ("clean", "verify-recent-chat"))

    def test_recent_codex_chat_found_when_claude_has_only_an_older_chat(self):
        worktree = self.merged_worktree("wt-mixed")
        slug = re.sub(r"[^a-zA-Z0-9]", "-", str(self.repo))
        claude = self.tmp / "home" / ".claude" / "projects" / slug
        codex = self.tmp / "home" / ".codex" / "sessions"
        for directory in (claude, codex):
            directory.mkdir(parents=True)
            (directory / "session.jsonl").write_text(json.dumps({"cwd": str(worktree)}) + "\n", encoding="utf-8")
        os.utime(claude / "session.jsonl", (1, 1))
        self.assertEqual(self.row(worktree), ("clean", "verify-recent-chat"))

    def test_prunable_worktree_holds(self):
        worktree = self.merged_worktree("wt-gone")
        shutil.rmtree(worktree)
        self.assertEqual(self.row(worktree), ("unreadable", "hold-kept"))

    def test_unreadable_status_is_never_safe(self):
        worktree = self.merged_worktree("wt-corrupt")
        (worktree / ".audit").mkdir()
        (worktree / ".audit" / "decisions.tsv").write_text("ts\n", encoding="utf-8")
        git_dir = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=worktree, env=self.env,
                                 check=True, stdout=subprocess.PIPE, text=True).stdout.strip()
        Path(git_dir, "index").write_bytes(b"not an index")
        self.assertEqual(self.row(worktree), ("unreadable", "hold-kept"))


class WorktreeAuditRepositoryTest(WorktreeAuditBaseTest):
    def setUp(self):
        self.assertIsNotNone(shutil.which("rg"), "required executable missing from PATH: rg")
        self.assertIsNotNone(shutil.which("jq"), "required executable missing from PATH: jq")
        super().setUp()

    def fixture(self, remote: str | None) -> Path:
        self.init("main")
        if remote is not None:
            self.git("remote", "add", "origin", remote)
        self.git("remote", "add", "upstream", "https://github.com/parent/project.git")
        worktree = self.tmp / "wt"
        self.git("worktree", "add", "-q", "-b", "feature-x", str(worktree))
        (worktree / "change.txt").write_text("unmerged\n", encoding="utf-8")
        subprocess.run(["git", "add", "change.txt"], cwd=worktree, env=self.env, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "change"], cwd=worktree,
                       env=self.env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "Path(os.environ['AUDIT_GH_LOG']).write_text(json.dumps(args))\n"
            "repo = args[args.index('--repo') + 1] if '--repo' in args else 'parent/project'\n"
            "state = 'OPEN' if repo in ('github.com/fork/project', 'example.com/fork/project') else 'MERGED'\n"
            "print(json.dumps([{'number': 17, 'state': state, 'headRefName': 'feature-x'}]))\n",
            encoding="utf-8",
        )
        gh.chmod(0o755)
        self.env.update(PATH=f"{bin_dir}:{self.env['PATH']}", AUDIT_GH_LOG=str(self.tmp / "gh-log"), GH_HOST="example.invalid")
        return worktree

    def assert_origin_query(self, remote: str, repository: str) -> None:
        worktree = self.fixture(remote)
        result = self.audit("-b", "main", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[2], row[5], row[7]), ("no", "#17/open", "hold-open-pr"))
        args = json.loads((self.tmp / "gh-log").read_text())
        self.assertEqual(args[args.index("--repo") + 1], repository)

    def test_queries_the_audited_scp_origin_instead_of_the_default_parent(self):
        self.assert_origin_query("git@github.com:fork/project.git", "github.com/fork/project")

    def test_queries_the_audited_https_origin(self):
        self.assert_origin_query("https://github.com/fork/project.git", "github.com/fork/project")

    def test_queries_the_audited_enterprise_origin(self):
        self.assert_origin_query("ssh://git@example.com/fork/project.git", "example.com/fork/project")

    def origin_cli(self, status: str) -> None:
        origin = self.tmp / "bin" / "origin"
        origin.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['AUDIT_ORIGIN_LOG']).write_text(json.dumps(sys.argv[1:]))\n"
            f"print(json.dumps([{{'number': 23, 'status': {status!r}, 'headRef': 'feature-x'}}]))\n",
            encoding="utf-8",
        )
        origin.chmod(0o755)
        self.env["AUDIT_ORIGIN_LOG"] = str(self.tmp / "origin-log")

    def test_origin_cli_draft_pr_holds_without_querying_gh(self):
        worktree = self.fixture("https://github.com/fork/project.git")
        self.origin_cli("draft")
        result = self.audit("-b", "main", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[2], row[5], row[7]), ("no", "#23/draft", "hold-open-pr"))
        self.assertEqual(json.loads((self.tmp / "origin-log").read_text()), [
            "pr", "list", "--author", "@me", "--state", "all", "--limit", "1000",
            "--json", "number,status,headRef",
        ])
        self.assertFalse((self.tmp / "gh-log").exists())

    def test_failing_origin_cli_falls_back_to_gh_and_fills_the_pr_column(self):
        worktree = self.fixture("https://github.com/fork/project.git")
        origin = self.tmp / "bin" / "origin"
        origin.write_text(
            f"#!{sys.executable}\nimport os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['AUDIT_ORIGIN_LOG']).write_text(' '.join(sys.argv[1:]))\n"
            "sys.stderr.write('origin: not authenticated\\n')\n"
            "sys.exit(1)\n",
            encoding="utf-8",
        )
        origin.chmod(0o755)
        self.env["AUDIT_ORIGIN_LOG"] = str(self.tmp / "origin-log")
        result = self.audit("-b", "main", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.tmp / "origin-log").exists(), "origin was never tried")
        args = json.loads((self.tmp / "gh-log").read_text())
        self.assertEqual(args[args.index("--repo") + 1], "github.com/fork/project")
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[2], row[5], row[7]), ("no", "#17/open", "hold-open-pr"))

    def test_origin_cli_merged_pr_is_safe(self):
        worktree = self.fixture("https://github.com/fork/project.git")
        self.origin_cli("merged")
        result = self.audit("-b", "main", str(self.repo))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[2], row[5], row[7]), ("no", "#23/merged", "safe"))

    def test_real_gh_uses_public_origin_despite_ambient_host(self):
        self.fixture("https://github.com/fork/project.git")
        real_gh = shutil.which("gh")
        self.assertIsNotNone(real_gh, "required executable missing from PATH: gh")
        self.assertIsNotNone(shutil.which("openssl"), "required executable missing from PATH: openssl")
        cert = self.tmp / "cert.pem"
        key = self.tmp / "key.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "1",
            "-subj", "/CN=api.github.com",
            "-addext", "subjectAltName=DNS:api.github.com,DNS:example.invalid",
        ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        requests = []

        class Proxy(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.settimeout(5)
                connect = b""
                while b"\r\n\r\n" not in connect:
                    data = self.request.recv(4096)
                    if not data:
                        return
                    connect += data
                target = connect.split(b" ")[1].decode()
                self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                with context.wrap_socket(self.request, server_side=True) as tls:
                    message = b""
                    while b"\r\n\r\n" not in message:
                        data = tls.recv(4096)
                        if not data:
                            return
                        message += data
                    requests.append((target, message.split(b" ")[1].decode()))
                    tls.sendall(b'HTTP/1.1 404 Not Found\r\nContent-Type: application/json\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}')

        (self.tmp / "bin" / "gh").unlink()
        (self.tmp / "bin" / "gh").symlink_to(real_gh)
        try:
            proxy = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Proxy)
        except PermissionError:
            # In a sandbox without bind permission, capture the request before transport.
            gh = self.tmp / "bin" / "gh"
            gh.unlink()
            gh.write_text('#!/bin/sh\nexec "$REAL_GH" "$@" 2>"$GH_TRACE"\n')
            gh.chmod(0o755)
            trace = self.tmp / "gh-debug"
            self.env.update(REAL_GH=real_gh, GH_TRACE=str(trace), GH_DEBUG="api", GH_TOKEN="test",
                            GH_ENTERPRISE_TOKEN="test", GH_CONFIG_DIR=str(self.tmp),
                            HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="", no_proxy="")
            result = self.audit("-b", "main")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(re.findall(r"Request to (https://\S+)", trace.read_text()), ["https://api.github.com/graphql"])
            return
        with proxy:
            worker = threading.Thread(target=proxy.serve_forever, daemon=True)
            worker.start()
            self.env.update(
                GH_TOKEN="test", GH_ENTERPRISE_TOKEN="test", GH_CONFIG_DIR=str(self.tmp),
                SSL_CERT_FILE=str(cert), HTTPS_PROXY=f"http://127.0.0.1:{proxy.server_address[1]}",
                NO_PROXY="", no_proxy="",
            )
            try:
                result = self.audit("-b", "main")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(requests, [("api.github.com:443", "/graphql")])
            finally:
                proxy.shutdown()
                worker.join()

    def fake_mktemp(self, refusal: str) -> Path:
        scratch = self.tmp / "scratch dir"
        scratch.mkdir()
        shim = self.tmp / "bin" / "mktemp"
        shim.write_text(f'#!/bin/sh\n{refusal}\nexec {shlex.quote(shutil.which("mktemp"))} "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        self.env["TMPDIR"] = str(scratch)
        return scratch

    def test_mktemp_that_ignores_tmpdir_without_a_template_still_audits(self):
        worktree = self.fixture("https://github.com/fork/project.git")
        self.fake_mktemp('case "$*" in *"$TMPDIR"/*) ;; *) echo "mktemp: Operation not permitted" >&2; exit 1 ;; esac')
        result = self.audit("-b", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[3], row[5], row[7]), ("clean", "#17/open", "hold-open-pr"))

    def test_any_failed_temp_file_stops_the_audit_before_it_prints(self):
        self.fixture("https://github.com/fork/project.git")
        merged_base = "feature-x"
        calls = self.tmp / "mktemp-calls"
        scratch = self.fake_mktemp('echo >> "$MKTEMP_CALLS"\n[ "$(wc -l < "$MKTEMP_CALLS")" -ne "$MKTEMP_FAILS_ON" ] || exit 1')
        for call in range(1, 4):
            with self.subTest(failed_call=call):
                calls.unlink(missing_ok=True)
                self.env.update(MKTEMP_CALLS=str(calls), MKTEMP_FAILS_ON=str(call))
                result = self.audit("-b", merged_base)
                self.assertEqual(result.stdout, "")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(list(scratch.glob("wt-audit.*")), [])
                self.assertEqual(len(calls.read_text().splitlines()), call)

    def test_relative_tmpdir_resolves_against_the_callers_directory(self):
        worktree = self.fixture("https://github.com/fork/project.git")
        (self.tmp / "scratch").mkdir()
        expected = self.tmp / "private" / "scratch"
        expected.mkdir(parents=True)
        (self.tmp / "private" / "sub").mkdir()
        (self.tmp / "link").symlink_to(self.tmp / "private" / "sub")
        self.fake_mktemp(f'case "$*" in {shlex.quote(str(expected))}/*) ;; *) echo "wrong directory: $*" >&2; exit 1 ;; esac')
        self.env["TMPDIR"] = "link/../scratch"
        self.env["CDPATH"] = "."
        result = subprocess.run(["bash", str(SCRIPT), "-b", "main", "repo"], cwd=self.tmp, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[3], row[5], row[7]), ("clean", "#17/open", "hold-open-pr"))

    def test_unreadable_pull_request_list_stops_the_audit_before_it_prints(self):
        self.fixture("https://github.com/fork/project.git")
        for cli in ("origin", "gh"):
            stub = self.tmp / "bin" / cli
            for reply in ("", '[{"number": 17'):
                with self.subTest(cli=cli, reply=reply):
                    stub.write_text(f"#!/bin/sh\nprintf %s {shlex.quote(reply)}\n", encoding="utf-8")
                    stub.chmod(0o755)
                    result = self.audit("-b", "feature-x")
                    self.assertEqual(result.stdout, "")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("could not parse the pull request list", result.stderr)
                    self.assertFalse((self.tmp / "gh-log").exists())
            stub.unlink()

    def test_failed_pull_request_lookup_holds_the_worktree(self):
        worktree = self.fixture("https://github.com/fork/project.git")
        jq = self.tmp / "bin" / "jq"
        jq.write_text(f'#!/bin/sh\ncase "$*" in *feature-x*) exit 5 ;; esac\nexec {shlex.quote(shutil.which("jq"))} "$@"\n', encoding="utf-8")
        jq.chmod(0o755)
        for cli in ("gh", "origin"):
            with self.subTest(cli=cli):
                if cli == "origin":
                    self.origin_cli("open")
                result = self.audit("-b", "feature-x")
                self.assertEqual(result.returncode, 0, result.stderr)
                row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
                self.assertEqual((row[2], row[3], row[5], row[7]), ("YES", "clean", "unreadable", "hold-open-pr"))

    def assert_unknown_origin(self, remote: str | None) -> None:
        worktree = self.fixture(remote)
        result = self.audit("-b", "main")
        self.assertEqual(result.returncode, 0, result.stderr)
        row = next(line.split("\t") for line in result.stdout.splitlines() if line.endswith(str(worktree)))
        self.assertEqual((row[2], row[5], row[7]), ("no", "-", "review"))
        self.assertFalse((self.tmp / "gh-log").exists())

    def test_missing_origin_keeps_pr_state_unknown_without_querying_gh(self):
        self.assert_unknown_origin(None)

    def test_local_origin_keeps_pr_state_unknown_without_querying_gh(self):
        self.assert_unknown_origin("/local/origin.git")

    def test_invalid_origin_keeps_pr_state_unknown_without_querying_gh(self):
        self.assert_unknown_origin("https://github.com/fork/project.git?token=PUBLIC_TEST_SENTINEL")


if __name__ == "__main__":
    unittest.main()
