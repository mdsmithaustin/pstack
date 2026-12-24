import argparse
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/poteto-mode/scripts/no-mistakes.py"
spec = importlib.util.spec_from_file_location("gate_review", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

HEAD, BASE = "a" * 40, "b" * 40
REVIEWER = "codex/example@high"
SNAPSHOT = f"""schema: branch-publication.v1
scope:
  repository_id: project
  branch: topic
inventory_complete: true
newest_run_id: "r1"
run:
  id: "r1"
  repository_id: project
  branch: topic
  status: completed
  outcome: passed
  head_sha: {HEAD}
  reviewed_head_sha: {HEAD}
  push_active: false
  steps[1]{{position,step,recorded,status}}:
    1,review,true,completed
runs[1]{{id,created_at,status,current_step}}:
  "r1",1,completed,null
other_running_run_ids[0]:
"""
HELP = "".join("      --" + name + " string   option\n" for name in
               "reviewer reviewer-model reviewer-effort caller-restrictions verification-plan "
               "no-publish-intent intent-file skip".split())
EXPORT = {
    "schema_version": 1,
    "run": {"id": "r1", "repo_id": "project", "branch": "topic", "head_sha": HEAD,
            "base_sha": BASE, "status": "completed"},
    "steps": [{"name": "review", "status": "completed", "carried_from": None,
               "rounds": [{"round": 1, "reviewed_head_sha": HEAD}]}],
    "invocations": [{"step_name": "review", "round": 1, "purpose": "review", "exit_status": "ok",
                     "agent": "codex", "model": "example", "duration_ms": 800, "delta_input_tokens": 50,
                     "delta_output_tokens": 10, "input_tokens": 8000}],
}


class Plan(unittest.TestCase):
    def setUp(self):
        clean = patch.dict(os.environ)
        clean.start()
        self.addCleanup(clean.stop)
        for key in ("SANDBOX_NAME", "NO_MISTAKES_GATE", "PSTACK_GATEKEEPER_GATE", "PSTACK_GATEKEEPER_HOME"):
            os.environ.pop(key, None)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        checkout = home / "checkout"
        checkout.mkdir()
        self.binary = str(home / "no-mistakes")
        Path(self.binary).touch(mode=0o700)
        self.info = dict(status="upstream", branch="topic", head=HEAD, root=str(checkout),
                         worktrees=[str(checkout)], gate="/fixture/repos/project.git")
        which = patch.object(gate.shutil, "which", return_value=self.binary)
        which.start()
        self.addCleanup(which.stop)
        self.responses = {
            (self.binary, "axi", "status", "--branch", "topic"): SNAPSHOT,
            (self.binary, "help", "axi", "run"): HELP,
            (self.binary, "help", "axi", "status"): "      --branch string   read inventory",
            (self.binary, "help", "export"): "no-mistakes export --run <id> --json",
        }

    def plan(self, endpoint="push", reviewer=REVIEWER, brief=False):
        with patch.object(gate, "read", side_effect=lambda *cmd: self.responses[cmd]), patch.object(gate, "pilot_repository", return_value=self.info):
            return gate.plan(argparse.Namespace(endpoint=endpoint, reviewer=reviewer, brief_gated=brief, harness=None,
                                                accept=None, coordinate=None, reuse_docs=False, upstream_binary=self.binary))

    def test_new_project_ignores_installed_binary_and_uncommitted_config(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(["git", "init", "-q"], cwd=temp, check=True)
            Path(temp, ".no-mistakes.yaml").touch()
            result = subprocess.run([sys.executable, str(SCRIPT), "plan", "--endpoint", "pr",
                                     "--reviewer", REVIEWER], cwd=temp, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout)["route"], "pstack")

    def test_local_and_nested_work_do_not_invoke_gate(self):
        self.responses.clear()
        self.assertEqual(self.plan("local")["route"], "pstack")
        os.environ["NO_MISTAKES_GATE"] = "1"
        self.assertEqual(self.plan()["route"], "outer-run")

    def test_only_read_commands_and_attended_options(self):
        for endpoint in ("push", "pr"):
            result = self.plan(endpoint)
            self.assertEqual(result["route"], "gate-candidate")
            self.assertEqual(result["new_run_options"], [
                "--reviewer", "codex", "--reviewer-model", "example", "--reviewer-effort", "high",
                "--no-publish-intent"] + (["--skip", "pr"] if endpoint == "push" else []))
            self.assertIn("--verification-plan", result["required_files"])

    def test_unsupported_arms_do_not_probe_or_invent_defaults(self):
        self.responses = {("git", "remote"): "no-mistakes\n"}
        for arm in ("fx/model@high", "hermes/model@medium", "pi/unqualified@high", "inherit-parent",
                    "model@medium", "codex/model", "claude/two@high,codex/other@low", "codex/model@high --yes", None):
            with self.subTest(arm=arm):
                self.assertEqual(self.plan(reviewer=arm)["route"], "pstack")

    def test_missing_optional_capability_keeps_review_without_inventory(self):
        self.assertEqual(self.plan(reviewer="pi/provider/model@high")["route"], "gate-candidate")
        del self.responses[(self.binary, "axi", "status", "--branch", "topic")]
        for topic in (("axi", "run"), ("export",), ("axi", "status")):
            cmd = (self.binary, "help", *topic)
            with self.subTest(topic=topic), patch.dict(self.responses, {cmd: "unavailable"}):
                self.assertEqual(self.plan()["route"], "pstack")

    def test_rejected_help_is_optional_but_broken_status_is_a_hold(self):
        def fail_at(target):
            def probe(*cmd):
                if cmd[1] == target:
                    raise subprocess.CalledProcessError(1, cmd)
                return self.responses[cmd]
            return probe

        args = argparse.Namespace(endpoint="pr", reviewer=REVIEWER, harness=None, upstream_binary=self.binary)
        with patch.object(gate, "read", side_effect=fail_at("help")):
            self.assertEqual(gate.upstream_plan(args, self.info)["route"], "pstack")
        with patch.object(gate, "read", side_effect=fail_at("axi")), self.assertRaises(subprocess.CalledProcessError):
            gate.upstream_plan(args, self.info)

    def test_unsupported_snapshot_schema_keeps_review_but_invalid_data_holds(self):
        cmd = (self.binary, "axi", "status", "--branch", "topic")
        self.responses[cmd] = SNAPSHOT.replace("branch-publication.v1", "branch-publication.v2")
        self.assertEqual(self.plan()["route"], "pstack")
        self.responses[cmd] = SNAPSHOT.split("\n", 1)[1]
        self.assertEqual(self.plan()["route"], "pstack")
        for invalid in ("error: unreadable", "", SNAPSHOT + "schema: branch-publication.v1\n"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.responses[cmd] = invalid
                self.plan()

    def test_active_or_ambiguous_inventory_holds(self):
        for old, new in (("status: completed", "status: running"), ("push_active: false", "push_active: true"),
                         ("ids[0]", "ids[1]"), ("inventory_complete: true", "inventory_complete: false"),
                         ("newest_run_id: \"r1\"", "newest_run_id: r2"), ("topic", "wrong-branch"), ("project", "wrong-project")):
            self.responses[(self.binary, "axi", "status", "--branch", "topic")] = SNAPSHOT.replace(old, new)
            with self.subTest(field=old), self.assertRaises(ValueError):
                self.plan()


class Evidence(unittest.TestCase):
    def inspect(self, data, snapshot=SNAPSHOT):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "branch")
            path.write_text(snapshot, encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPT), "inspect", "-", "--snapshot", str(path),
                                     "--base", BASE, "--head", HEAD, "--reviewer", REVIEWER],
                                    text=True, input=json.dumps(data), capture_output=True)
            return result.returncode, json.loads(result.stdout)

    def test_first_submission_needs_a_resolved_comparison_base(self):
        data = deepcopy(EXPORT)
        data["run"]["base_sha"] = "0" * 40
        self.assertEqual(self.inspect(data)[0], 2)
        review = data["steps"][0]["rounds"][-1]
        review["review_base_sha"] = BASE
        self.assertEqual(self.inspect(data)[0], 0)
        review["review_base_sha"] = HEAD
        self.assertEqual(self.inspect(data)[0], 2)
        data["run"]["base_sha"] = BASE
        self.assertEqual(self.inspect(data)[0], 2)

    def test_match_is_evidence_only(self):
        for status, outcome in (("completed", "passed"), ("checks_passed", "checks-passed")):
            data = deepcopy(EXPORT)
            data["run"]["status"] = status
            code, report = self.inspect(data, SNAPSHOT.replace("status: completed", "status: " + status)
                                        .replace("outcome: passed", "outcome: " + outcome))
            self.assertEqual(code, 0, report)
            self.assertEqual(report["review"], "matching-records")
            self.assertTrue(report["pending"])

    def test_branch_push_keeps_delivery_skips_visible(self):
        data = deepcopy(EXPORT)
        snap = SNAPSHOT.replace("outcome: passed", "outcome: passed-with-skips")
        data["steps"].extend({"name": name, "status": "skipped", "carried_from": None} for name in ("pr", "ci"))
        code, report = self.inspect(data, snap)
        self.assertEqual(code, 0)
        self.assertEqual(report["skipped"], ["ci", "pr"])
        data["steps"].append({"name": "test", "status": "skipped", "carried_from": None})
        self.assertEqual(self.inspect(data, snap)[0], 2)

    def test_reject_qualified_or_revoked_approval(self):
        for snap in (SNAPSHOT.replace("outcome: passed", "outcome: passed-with-override"),
                     SNAPSHOT.replace("reviewed_head_sha: " + HEAD, "reviewed_head_sha: null"),
                     SNAPSHOT.replace("project", "other"), SNAPSHOT.replace("r1", "r2")):
            self.assertEqual(self.inspect(EXPORT, snap)[0], 2)

    def test_reject_nonmatching_or_incomplete_records(self):
        for section, key, value in (("run", "base_sha", HEAD), ("run", "head_sha", BASE),
                                    ("steps", "rounds", []), ("steps", "status", "skipped"),
                                    ("steps", "carried_from", {"run_id": "older", "step_id": "s1"}),
                                    ("steps", "rounds", [{"round": 1, "reviewed_head_sha": BASE}]),
                                    ("invocations", "model", None), ("invocations", "exit_status", "failed"),
                                    ("invocations", "purpose", "review-coverage")):
            data = deepcopy(EXPORT)
            (data[section] if section == "run" else data[section][0])[key] = value
            with self.subTest(key=key):
                self.assertEqual(self.inspect(data)[0], 2)
        self.assertEqual(self.inspect({"schema_version": 2})[0], 2)

    def test_delta_cost_preserves_unknowns_and_carried_work(self):
        data = deepcopy(EXPORT)
        data["invocations"].append(dict(data["invocations"][0], delta_output_tokens=None))
        source = {"run_id": "older", "step_id": "s2"}
        data["steps"].append({"name": "test", "carried_from": source})
        result = gate.metrics(data)
        self.assertEqual(result["by_purpose"], {"review": {"calls": 2, "duration_ms": 1600,
                                                           "delta_input_tokens": 100, "delta_output_tokens": None}})
        self.assertEqual(result["carried"], {"test": source})


class Repair(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "pstack-nm-trial"
        self.remote = self.home / "repos/project.git"
        self.file = self.home / "pstack-repairs/project.json"
        self.file.parent.mkdir(parents=True)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = dict(os.environ, NM_HOME=str(self.home), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="fixture", GIT_COMMITTER_NAME="fixture",
                        GIT_AUTHOR_EMAIL="gate-fixture", GIT_COMMITTER_EMAIL="gate-fixture")
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
            self.env.pop(key, None)
        self.git("init", "-q", "-b", "topic")
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("remote", "add", "no-mistakes", str(self.remote))
        self.guide = self.repo / "README.md"
        self.guide.write_text("Old example\n")
        self.base = self.commit("base")
        (self.repo / "fees.py").write_text("RATE = 6\n")
        self.reviewed = self.commit("change")
        self.guide.write_text("New example\n")
        self.data = deepcopy(EXPORT)
        self.data["run"].update(base_sha=self.base, submitted_head_sha=self.reviewed)
        self.data["steps"] = [
            dict(name=name, status="completed", exit_code=0, carried_from=None,
                 rounds=[dict(round=1, trigger="initial", gate=dict(action=None))])
            for name in ("review", "test", "document", "lint")]
        self.data["steps"][0]["rounds"][0].update(reviewed_head_sha=self.reviewed, review_base_sha=self.base)
        self.data["steps"].extend(dict(name=k, status="skipped", carried_from=None) for k in ("push", "pr", "ci"))
        self.data["invocations"][0]["id"] = "review"
        for name in ("test", "document"):
            self.data["invocations"].append(dict(EXPORT["invocations"][0], id=name, purpose=name,
                                                 step_name=name, model="builder"))
        self.receipt = dict(schema="pstack-repair.v1", repo="project", run="r1", branch="topic",
                            base=self.base, reviewed=self.reviewed, paths=["README.md"], verdict="pass",
                            usage="reader-only", exceptions="none", reader=REVIEWER, reader_session="independent",
                            document_invocation="document", search="no old claims", examples="checked 18")
        self.finish()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env, text=True).strip()

    def commit(self, message, *flags):
        self.git("add", "-A")
        self.git("commit", "-qm", message, *flags)
        return self.git("rev-parse", "HEAD")

    def finish(self, *flags):
        self.head = self.commit("no-mistakes(document): correct guide", *flags)
        self.git("--git-dir=" + str(self.remote), "fetch", "-q", str(self.repo),
                 "+HEAD:refs/no-mistakes/recover/r1")
        self.data["run"]["head_sha"] = self.receipt["head"] = self.head
        (self.root / "snapshot").write_text(SNAPSHOT.replace("reviewed_head_sha: " + HEAD,
                                                           "reviewed_head_sha: " + self.reviewed)
                                           .replace(HEAD, self.head))

    def check(self, enabled=True, **changes):
        self.file.write_text(json.dumps(self.receipt | changes))
        argv = [sys.executable, str(SCRIPT), "inspect", "-", "--snapshot", str(self.root / "snapshot"),
                "--base", self.base, "--head", self.head, "--reviewer", REVIEWER]
        result = subprocess.run(argv + (["--docs-repair"] if enabled else []), cwd=self.repo, env=self.env,
                                input=json.dumps(self.data), capture_output=True, text=True)
        report = json.loads(result.stdout)
        self.assertIn(result.returncode, (0, 2))
        return report.get("review", report.get("route"))

    def test_opt_in_separates_scopes(self):
        self.assertEqual(self.check(False), "hold")
        self.assertEqual(self.check(), "code-plus-docs")
        (self.repo / "untracked").touch()
        self.assertEqual(self.check(), "hold")

    def test_reject_other_evidence(self):
        for key, value in dict(repo="other", run="r2", base=self.head, reviewed=self.base, head=self.reviewed,
                               paths=["AGENTS.md"], verdict="unverified", usage="executable", exceptions="override",
                               examples="", search=" ", reader="codex/builder@low", reader_session="document",
                               document_invocation="review").items():
            with self.subTest(field=key):
                self.assertEqual(self.check(**{key: value}), "hold")

    def test_reject_incomplete_and_carried(self):
        for step in self.data["steps"][1:4]:
            for key, value in (("status", "failed"), ("carried_from", {"step_id": "old"})):
                with self.subTest(step=step["name"], field=key), patch.dict(step, {key: value}):
                    self.assertEqual(self.check(), "hold")
        self.data["steps"][1]["rounds"][0]["gate"]["action"] = "override"
        self.assertEqual(self.check(), "hold")

    def test_reject_prompt_or_code_even_with_valid_receipt(self):
        for path in ("AGENTS.md", "fees.py"):
            (self.repo / path).write_text("more changes")
            self.finish("--amend")
            self.assertEqual(self.check(), "hold")
            if path == "AGENTS.md":
                (self.repo / path).unlink()

    def test_reject_other_gate_or_missing_recovery(self):
        self.git("remote", "set-url", "no-mistakes", str(self.root))
        self.assertEqual(self.check(), "hold")
        self.git("remote", "set-url", "no-mistakes", str(self.remote))
        self.git("--git-dir=" + str(self.remote), "update-ref", "-d", "refs/no-mistakes/recover/r1")
        self.assertEqual(self.check(), "hold")

    def test_reject_renamed_guide_or_linked_receipt(self):
        self.file.symlink_to(self.root / "other.json")
        self.assertEqual(self.check(), "hold")
        self.file.unlink()
        self.guide.rename(self.repo / "OTHER.md")
        self.finish("--amend")
        self.assertEqual(self.check(), "hold")

    def test_reject_mode_change_or_binary(self):
        self.guide.chmod(0o755)
        self.finish("--amend")
        self.assertEqual(self.check(), "hold")
        self.guide.chmod(0o644)
        self.guide.write_bytes(b"bad\0content")
        self.finish("--amend")
        self.assertEqual(self.check(), "hold")

    def test_reject_extra_commit(self):
        self.guide.write_text("another change")
        self.finish()
        self.assertEqual(self.check(), "hold")
