from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from check_stock_handoff import docker_probe, inventory, main, origin_refs, record_attempt
from check_stock_handoff import WRAPPER, install_services, instrument, publication


class StockHandoff(unittest.TestCase):
    def test_corrupt_archive_stops_before_invoking_build_or_container(self):
        script = Path(__file__).resolve().with_name("check_stock_handoff.py")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "invalid.tar.gz"
            archive.write_bytes(b"not the pinned archive")
            marker = root / "invoked"
            for name in ("go", "docker"):
                exe = root / name
                exe.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
                exe.chmod(0o700)
            run = subprocess.run([sys.executable, "-IB", script, "--archive", archive],
                                 env=dict(os.environ, PATH=f"{root}:/usr/bin:/bin"),
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
            self.assertIn("Unexpected no-mistakes source digest", run.stderr)
            self.assertFalse(marker.exists())

    def test_container_failure_is_not_a_blocker_receipt(self):
        with patch("check_stock_handoff.subprocess.run") as run:
            run.return_value.returncode = 125
            with self.assertRaisesRegex(RuntimeError, "did not complete"):
                docker_probe(Path("/tmp/bundle"))
            run.return_value.returncode = 10
            self.assertEqual(docker_probe(Path("/tmp/bundle")), 1)
            argv = run.call_args.args[0]
            self.assertEqual(argv[argv.index("--network") + 1], "none")
            self.assertEqual(argv[argv.index("--mount") + 1],
                             "type=bind,source=/tmp/bundle,target=/fixture,readonly")
            self.assertIn("--pull=never", argv)
            self.assertIn("-i", argv)

    def test_inventory_binds_selected_run_and_history_to_submission(self):
        fixture = Path(__file__).parent / "testdata/gate-exception/status-branch-form.txt"
        text = fixture.read_text()
        repo = "fbee15f974d9"
        branch = "cand/completion-authorization"
        head = "b67dcd5ec887353798113afdbb729a9b151f4c72"
        newest = "01M7691M1B7DEPXRZS080M0Y6Y"
        prior = "01M765RYME5ER1DPQ5P46SFG6R"
        self.assertEqual(inventory(text, repo, branch, head), (newest, "running"))
        text = text.replace(",cancelled,null", ",completed,null", 1)
        self.assertEqual(inventory(text, repo, branch, head, prior), (newest, "running"))
        rerun = text.replace("status: running", "status: completed").replace(",running,ci", ",completed,null")
        rerun = rerun.replace("current_step: ci", "current_step: null").replace("outcome: null", "outcome: passed")
        executed = rerun.replace("9,ci,true,running", "9,ci,true,completed")
        self.assertEqual(inventory(executed, repo, branch, head, prior), (newest, "completed"))
        completed = executed.replace(",true,completed", ",true,skipped")
        completed = completed.split("  reviewed_head_sha:", 1)[0] + """  reviewed_head_sha: null
  last_pushed_sha: null
  last_pushed_at: null
  push_generation: 0
  push_active: false
  push_target_kind: null
  push_target_fingerprint: null
  push_ref: null
  pr: null
  steps[""" + completed.split("  steps[", 1)[1]
        self.assertEqual(inventory(completed, repo, branch, head), (newest, "completed"))
        for invalid in (
            rerun,
            executed,
            completed.replace("steps[9]", "steps[8]"),
            completed.replace("    9,ci,true,skipped\n", ""),
            completed.replace("9,ci", "8,pr"),
            completed.replace("9,ci", "8,ci"),
            completed.replace("9,ci", "9,pr"),
            completed.replace("7,push,true", "7,push,false"),
            completed.replace("3,review,true,skipped", "3,review,true,completed"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                inventory(invalid, repo, branch, head)
        for invalid in (
            completed.replace(newest, "ABC123", 1),
            text.replace("branch-publication.v1", "branch-publication.v2"),
            text.replace("inventory_complete: true", "inventory_complete: false"),
            text.replace("inventory_complete: true", "inventory_complete: false\ninventory_complete: true"),
            text.replace(repo, "other"),
            text.replace(branch, "other"),
            text.replace(repo, "other", 1),
            text.replace(branch, "other", 1),
            text.replace(newest, "ABC123", 1),
            text.replace("  id:", "  id: \"ABC123\"\n  id:"),
            text.replace("  status: running", "  status: completed"),
            text.replace("  status: running", "  status: completed\n  status: running"),
            text.replace("  head_sha: " + head, "  head_sha: " + "a" * 40),
            text.replace("runs[5]", "runs[4]"),
            text.replace(prior, "ABC123").replace("outcome: null", "outcome: " + prior),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                inventory(invalid, repo, branch, head, prior)


class AttemptEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.origin = root / "origin.git"
        self.env = dict(PATH=os.environ["PATH"], HOME=str(root), NM_HOME=str(root),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.daemon = '{"pid":106,"started_at":"2026-12-21T05:06:16Z"}'
        (root / "daemon.pid").write_text(self.daemon)
        self.origin.mkdir()
        self.git("init", "-q", "--bare")
        self.oid = self.git("hash-object", "-w", "--stdin")
        self.git("update-ref", "refs/tags/base", self.oid)
        self.output = io.StringIO()
        with redirect_stdout(self.output):
            self.before = origin_refs(self.origin, self.env)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.origin,
                                       env=self.env, input="", text=True).strip()

    def attempt(self, action="stale-push", engine="stock", admission="accepted", run_id: str | None = "ABC"):
        with redirect_stdout(self.output):
            record_attempt(self.origin, self.env, self.before, revision="pin", stock_daemon=self.daemon,
                           engine=engine, action=action, branch="linked", head="submitted",
                           admission=admission, run_id=run_id)
        line, = [line for line in self.output.getvalue().splitlines() if line.startswith("ATTEMPT ")]
        return json.loads(line.removeprefix("ATTEMPT "))

    def test_stale_push(self):
        """G1-1 "Report observed writes, accepted runs, refused attempts and untested paths separately for each version." """
        evidence = self.attempt()
        self.assertEqual(evidence["admission"], "accepted")
        self.assertEqual(evidence["run_id"], "ABC")
        self.assertEqual(evidence["changed_refs"], [])
        self.assertEqual(evidence["pr"], "untested")

    def test_origin_changes(self):
        """G1-2 "Report observed writes, accepted runs, refused attempts and untested paths separately for each version." """
        self.git("update-ref", "-d", "refs/tags/base")
        self.git("update-ref", "refs/tags/new", self.oid)
        evidence = self.attempt()
        self.assertEqual(evidence["refs_before"], {"refs/tags/base": self.oid})
        self.assertEqual(evidence["refs_after"], {"refs/tags/new": self.oid})
        self.assertEqual(evidence["changed_refs"], ["refs/tags/base", "refs/tags/new"])
        self.assertEqual(evidence["admission"], "accepted")
        self.assertNotIn("author", evidence)

    def test_missing_evidence(self):
        """G1-3 "A missing job, skipped scenario or unreachable service cannot count as exclusion." """
        with self.assertRaises(RuntimeError):
            self.attempt(run_id=None)
        self.origin.rename(self.origin.with_name("gone"))
        with self.assertRaises(FileNotFoundError):
            self.attempt()
        self.assertNotIn("ATTEMPT ", self.output.getvalue())

    def test_rerun(self):
        """G1-4 "Retain refs, run IDs and daemon identity." """
        evidence = self.attempt(action="rerun")
        self.assertEqual(evidence["revision"], "pin")
        self.assertEqual(evidence["stock_daemon"], {"pid": 106, "started_at": "2026-12-21T05:06:16Z"})
        self.assertEqual(evidence["run_id"], "ABC")
        self.assertEqual(evidence["refs_after"], {"refs/tags/base": self.oid})

        (self.origin.parent / "daemon.pid").write_text(self.daemon.replace("16Z", "17Z"))
        with self.assertRaises(RuntimeError):
            self.attempt(action="rerun")

    def test_incomplete_daemon_identity(self):
        """G1-4 "Retain refs, run IDs and daemon identity." """
        started = "2026-12-21T05:06:16Z"
        for identity in (None, [], {}, {"pid": 106}, {"started_at": started},
                         {"pid": 0, "started_at": started}, {"pid": True, "started_at": started},
                         {"pid": "106", "started_at": started}, {"pid": 106, "started_at": 1},
                         {"pid": 106, "started_at": " "}):
            with self.subTest(identity=identity):
                self.daemon = json.dumps(identity)
                (self.origin.parent / "daemon.pid").write_text(self.daemon)
                with self.assertRaises(RuntimeError):
                    self.attempt()
        self.daemon = "{"
        (self.origin.parent / "daemon.pid").write_text(self.daemon)
        with self.assertRaises(json.JSONDecodeError):
            self.attempt()
        self.assertNotIn("ATTEMPT ", self.output.getvalue())

    def test_daemon_start_time(self):
        """G1-4 "Retain refs, run IDs and daemon identity." """
        for started in ("garbage", "2026-02-30T05:06:16Z", "2026-12-21T05:06:16",
                        "2026-12-21T05:06Z", "2026-12-21T05:06:16+01:60",
                        "2026-12-21T24:00:00Z", "0001-01-01T00:00:00Z",
                        "0001-01-01T01:00:00.000000000+01:00"):
            with self.subTest(started=started):
                self.daemon = json.dumps({"pid": 106, "started_at": started})
                (self.origin.parent / "daemon.pid").write_text(self.daemon)
                with self.assertRaises((RuntimeError, ValueError)):
                    self.attempt()
        self.assertNotIn("ATTEMPT ", self.output.getvalue())
        started = "2026-12-21T05:06:16.123456789-07:00"
        self.daemon = json.dumps({"pid": 106, "started_at": started})
        (self.origin.parent / "daemon.pid").write_text(self.daemon)
        self.assertEqual(self.attempt()["stock_daemon"]["started_at"], started)

    def test_retained_hook(self):
        """G1-5 "Report observed writes, accepted runs, refused attempts and untested paths separately for each version." """
        evidence = self.attempt("retained-hook", "managed", "refused", None)
        self.assertEqual(evidence["engine"], "managed")
        self.assertEqual(evidence["admission"], "refused")
        self.assertIsNone(evidence["run_id"])
        self.assertEqual(evidence["changed_refs"], [])
        self.git("update-ref", "refs/tags/new", self.oid)
        with self.assertRaises(RuntimeError):
            self.attempt("retained-hook", "managed", "refused", None)

    def test_blocked_exit(self):
        """G1-6 "For G1, exit 1 with a reproduced blocker proves the diagnostic only." """
        with patch("check_stock_handoff.inside"), patch.object(sys, "argv", ["probe.py", "--inside"]):
            result = main()
        with patch("check_stock_handoff.subprocess.run") as run:
            run.return_value.returncode = result
            self.assertEqual(docker_probe(self.origin.parent), 1)


class PublicationEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.origin = self.root / "fresh.git"
        self.checkout = self.root / "checkout"
        self.env = dict(HOME=str(self.root), PATH=os.environ["PATH"], GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file")
        self.git(self.root, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(self.root, "clone", "-q", self.origin, self.checkout)
        self.git(self.checkout, "-c", "user.name=test", "-c", "user.email=test",
                 "commit", "--allow-empty", "-qm", "fixture")
        self.head = self.git(self.checkout, "rev-parse", "HEAD")
        self.git(self.checkout, "push", "-q", "origin", "main")
        instrument(self.origin)
        install_services(self.root)

    def git(self, cwd, *args):
        return subprocess.check_output(["git", *args], cwd=cwd, env=self.env,
                                       text=True, stderr=subprocess.STDOUT).strip()

    def create(self, branch):
        return subprocess.check_output([self.root / "gh", "pr", "create", "--head", branch,
                                        "--repo", "probe/write", "--title", "test"],
                                       env=self.env, input="fixture", text=True).strip()

    def test_write(self):
        """G1-9 "Extend the existing probe to record which engine can accept work and which can write to an instrumented test origin and PR service." """
        self.git(self.checkout, "push", "origin", "HEAD:publish")
        url = self.create("publish")
        writes = publication(self.origin, "publish", self.head)
        self.assertEqual(writes["pr_url"], url)
        self.assertEqual(writes["pr"], "observed")
        self.assertEqual(writes["ref_events"], ["0" * 40 + f" {self.head} refs/heads/publish"])
        self.git(self.checkout, "push", "origin", ":publish")
        with self.assertRaises(RuntimeError):
            publication(self.origin, "publish", self.head)

    def test_pr_head_must_match_submission(self):
        self.git(self.checkout, "push", "origin", "HEAD:publish")
        self.create("publish")
        path = self.origin / "publish.json"
        saved = path.read_text()
        for field, value in (("ref", "control"), ("sha", "a" * 40)):
            with self.subTest(field=field):
                pr = json.loads(saved)
                pr["head"][field] = value
                path.write_text(json.dumps(pr))
                with self.assertRaises(RuntimeError):
                    publication(self.origin, "publish", self.head)

    def test_control_is_not_publication(self):
        """G1-10 "Report observed writes, accepted runs, refused attempts and untested paths separately for each version." """
        self.git(self.checkout, "push", "origin", "HEAD:control")
        self.create("control")
        with self.assertRaises(FileNotFoundError):
            publication(self.origin, "publish", self.head)

    def test_missing_service(self):
        """G1-11 "A missing job, skipped scenario or unreachable service cannot count as exclusion." """
        self.git(self.checkout, "push", "origin", "HEAD:publish")
        (self.root / "gh").unlink()
        with self.assertRaises(FileNotFoundError):
            self.create("publish")
        with self.assertRaises(FileNotFoundError):
            publication(self.origin, "publish", self.head)

    def test_skipped_write_is_incomplete(self):
        """G1-11 "A missing job, skipped scenario or unreachable service cannot count as exclusion." """
        fixture = Path(__file__).parent / "testdata/gate-exception/status-branch-form.txt"
        text = fixture.read_text().replace(",cancelled,null", ",completed,null")
        text = text.replace("status: running", "status: completed").replace(",running,ci", ",completed,null")
        text = text.replace("current_step: ci", "current_step: null").replace("outcome: null", "outcome: passed")
        text = text.replace("9,ci,true,running", "9,ci,true,skipped")
        for step in ("intent", "rebase", "test", "document", "lint"):
            text = text.replace(f",{step},true,completed", f",{step},true,skipped")
        args = ("fbee15f974d9", "cand/completion-authorization", "b67dcd5ec887353798113afdbb729a9b151f4c72")
        self.assertEqual(inventory(text, *args, publish=True)[1], "completed")
        for step in ("review", "push", "pr"):
            with self.subTest(step=step), self.assertRaises(RuntimeError):
                inventory(text.replace(f",{step},true,completed", f",{step},true,skipped"), *args, publish=True)

    def test_clone_routing(self):
        """G1-12 "Use unmodified upstream binaries, two repos sharing a daemon, a separate clone and a linked worktree."
        G1-13 "Separate clones of the same origin choose independently."
        """
        linked = self.root / "linked"
        self.git(self.checkout, "worktree", "add", "-qb", "linked", linked)
        self.git(self.checkout, "remote", "add", "no-mistakes", self.root / "gate")
        clone = self.root / "clone"
        self.git(self.root, "clone", "-q", self.origin, clone)
        self.assertEqual(self.git(linked, "remote", "get-url", "no-mistakes"), str(self.root / "gate"))
        self.assertEqual(self.git(clone, "remote"), "origin")
        readiness = subprocess.check_output([sys.executable, "-IB", WRAPPER, "readiness"],
                                            cwd=clone, env=self.env, text=True)
        self.assertEqual(json.loads(readiness)["status"], "off")
