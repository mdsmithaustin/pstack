import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

BUILD = Path(__file__).resolve().parent / "integrations/gatekeeper"
SCRIPTS = Path(__file__).resolve().parents[1] / "skills/poteto-mode/scripts"


class Readiness(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.repo = self.home / "consumer project"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in ("PSTACK_GATEKEEPER_GATE", "PSTACK_GATEKEEPER_HOME")
                    and not k.startswith(("GIT_", "NM_", "NO_MISTAKES", "SANDBOX_"))}
        self.env.update(HOME=str(self.home), XDG_CACHE_HOME=str(self.home / "cache"),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.home / "gitconfig"),
                        PATH=str(self.home) + os.pathsep + self.env["PATH"])
        self.marker = self.home / "invoked"
        self.stock = self.home / "no-mistakes"
        self.stock.write_text('#!/bin/sh\ntouch "$HOME/invoked"\nexit 1\n')
        self.stock.chmod(0o700)
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://example.invalid/private.git?token=secret")
        self.git("-c", "user.name=test", "-c", "user.email=gate-fixture", "commit", "-qm", "base", "--allow-empty")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def git(self, *cmd):
        return subprocess.check_output(["git", *cmd], cwd=self.repo, env=self.env, text=True).strip()

    def call(self, *args, code=0, legacy=False):
        script = "gate-review.py" if legacy else "no-mistakes.py"
        p = subprocess.run([sys.executable, "-IB", str(SCRIPTS / script), *args], cwd=self.repo,
                           capture_output=True, text=True, env=self.env, timeout=15)
        self.assertNotIn("secret", p.stdout + p.stderr)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def gate(self, home=".no-mistakes"):
        gate = self.home / home / "repos" / "example.git"
        self.git("init", "-q", "--bare", str(gate))
        for hook in ("pre-receive", "post-receive"):
            path = gate / "hooks" / hook
            path.write_text(self.stock.read_text())
            path.chmod(0o700)
        self.git("remote", "add", "no-mistakes", str(gate))
        return gate

    def test_off_ignores_untracked_policy_and_installed_executable(self):
        (self.repo / ".no-mistakes.yaml").touch()
        result = self.call("readiness")
        self.assertEqual(result["status"], "off")
        self.assertEqual(result["policy"]["default"], "absent")
        for legacy in (True, False):
            self.assertEqual(self.call("plan", "--endpoint", "pr", legacy=legacy)["route"], "pstack")
        self.assertFalse((self.home / "cache").exists())
        self.assertFalse((self.home / ".no-mistakes").exists())
        self.assertFalse(self.marker.exists())

    def test_host_cache_and_global_decline_outside_git(self):
        self.repo = self.home
        result = self.call("build-status")
        self.assertEqual(result["offer"], "prepare")
        build = result["private_build"]
        self.assertFalse(build["cached"])
        self.assertFalse((self.home / "cache").exists())
        self.git("config", "--global", "pstack.noMistakesOffer", "false")
        self.assertIsNone(self.call("build-status")["offer"])
        self.git("config", "--global", "--unset", "pstack.noMistakesOffer")
        self.assertEqual(self.call("build-status")["offer"], "prepare")
        binary = self.home / "cache/pstack/no-mistakes" / build["key"] / "no-mistakes"
        binary.parent.mkdir(parents=True)
        binary.symlink_to(self.stock)
        self.assertFalse(self.call("build-status")["private_build"]["cached"])
        binary.unlink()
        binary.touch(mode=0o700)
        ready = self.call("build-status")
        self.assertTrue(ready["private_build"]["cached"])
        self.assertIsNone(ready["offer"])
        self.assertFalse(self.marker.exists())

    def test_decline_shared_across_worktrees_without_changing_registration(self):
        gate = self.gate()
        self.git("remote", "add", "upstream", "https://github.com/cursor/plugins.git")
        origin = "https://github.com/mdsmithaustin/pstack.git"
        self.git("remote", "set-url", "origin", origin)
        proposal = self.call("readiness")
        self.assertEqual(proposal["publication"], {"push": origin, "pr": origin})
        self.assertEqual(proposal["offer"], "transition")
        self.git("config", "--local", "pstack.noMistakesOffer", "false")
        linked = self.home / "linked"
        self.git("worktree", "add", "-qb", "feature", str(linked))
        self.repo = linked
        result = self.call("readiness")
        self.assertEqual(result["status"], "upstream")
        self.assertIsNone(result["offer"])
        self.assertEqual(self.git("remote", "get-url", "no-mistakes"), str(gate))
        self.call("activate", code=2)
        binary = self.home / "cache/pstack/no-mistakes" / result["private_build"]["key"] / "no-mistakes"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o700)
        self.assertIsNone(self.call("readiness")["offer"])
        self.git("config", "--local", "--unset", "pstack.noMistakesOffer")
        self.assertEqual(self.call("readiness")["offer"], "transition")
        self.assertFalse(self.marker.exists())

    def test_activation_offer_requires_a_supported_origin(self):
        self.assertEqual(self.call("readiness")["offer"], "prepare")
        self.git("remote", "set-url", "origin", "https://example.invalid/project.git")
        self.assertEqual(self.call("readiness")["offer"], "activate")
        self.git("remote", "set-url", "--push", "origin", "https://example.invalid/elsewhere.git")
        self.assertEqual(self.call("readiness")["offer"], "prepare")
        self.assertFalse((self.home / "cache").exists())

    def test_push_url_must_match_origin_even_at_the_line_ending(self):
        origin = "https://example.invalid/project.git"
        self.git("remote", "set-url", "origin", origin)
        self.git("remote", "add", "upstream", "https://example.invalid/parent.git")
        for suffix in ("\n", "\r"):
            with self.subTest(suffix=suffix):
                self.git("config", "remote.origin.pushurl", origin + suffix)
                result = self.call("readiness")
                self.assertIsNone(result.get("publication"))
                self.assertNotEqual(result["offer"], "activate")

    def test_transition_never_displays_or_offers_ambiguous_origin(self):
        self.gate()
        self.git("remote", "add", "upstream", "https://example.invalid/parent.git")
        for url in ("https://secret@example.invalid/project.git", "https://example.invalid/project.git?secret"):
            self.git("remote", "set-url", "origin", url)
            result = self.call("readiness")
            self.assertEqual(result["status"], "upstream")
            self.assertIsNone(result["offer"])
            self.assertIsNone(result.get("publication"))
        self.git("remote", "set-url", "origin", "git@localhost:org/project.git")
        self.assertEqual(self.call("readiness")["offer"], "transition")
        self.git("remote", "set-url", "--add", "origin", "https://example.invalid/extra.git")
        self.assertIsNone(self.call("readiness")["offer"])
        self.assertFalse(self.marker.exists())

    def test_offers_never_override_a_hold(self):
        self.git("remote", "set-url", "origin", "https://example.invalid/project.git")
        self.git("config", "--global", "pstack.noMistakesOffer", "false")
        result = self.call("readiness", "--brief-gated")
        self.assertIsNone(result["offer"])
        self.assertEqual(result["status"], "required")
        self.call("plan", "--brief-gated", code=2)
        self.git("config", "--global", "--unset", "pstack.noMistakesOffer")
        self.gate()
        self.stock.unlink()
        self.stock.symlink_to(self.repo / "fake")
        (self.repo / "fake").touch(mode=0o700)
        self.assertIsNone(self.call("readiness")["offer"])

    def test_tracked_policy_missing_gate_and_branch_drift(self):
        path = self.repo / ".no-mistakes.yaml"
        path.write_text("auto_fix:\n  review: 3\n")
        self.git("add", path.name)
        self.git("-c", "user.name=test", "-c", "user.email=gate-fixture", "commit", "-qm", "policy")
        self.assertEqual(self.call("readiness")["status"], "required")
        self.assertEqual(self.call("plan", "--endpoint", "pr", code=2)["route"], "hold")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "HEAD~1")
        result = self.call("readiness")
        self.assertEqual(result["status"], "required")
        self.assertTrue(result["policy"]["differs"])
        self.assertIsNone(result["branch"])
        self.assertFalse(self.marker.exists())

    def test_stock_is_read_only_and_never_accepts_trial_options(self):
        gate = self.gate()
        before = {f: f.stat().st_mtime_ns for f in self.home.rglob("*")}
        result = self.call("readiness")
        self.assertEqual(result["status"], "upstream")
        self.assertEqual(before, {f: f.stat().st_mtime_ns for f in self.home.rglob("*")})
        self.call("plan", "--harness", "codex", "--builder", "feature", "--accept", "guess", code=2)
        self.assertFalse(self.marker.exists())
        (gate / "hooks/post-receive").unlink()
        self.assertEqual(self.call("readiness")["status"], "conflict")

    def test_conflicting_fetch_push_or_home_never_probes(self):
        self.gate()
        self.env["NM_HOME"] = str(self.home / "elsewhere")
        self.assertEqual(self.call("readiness")["status"], "conflict")
        del self.env["NM_HOME"]
        self.git("remote", "set-url", "--push", "no-mistakes", "https://secregate-fixture/a.git")
        self.assertEqual(self.call("readiness")["status"], "conflict")
        for legacy in (True, False):
            self.call("plan", "--endpoint", "pr", "--reviewer", "codex/example@high", code=2, legacy=legacy)
        self.assertFalse(self.marker.exists())

    def test_trial_never_falls_back_to_stock(self):
        self.gate("pstack-nm-trial")
        self.assertEqual(self.call("readiness")["status"], "conflict")
        self.env["NM_HOME"] = str(self.home / "pstack-nm-trial")
        self.assertEqual(self.call("readiness")["status"], "trial")
        for legacy in (True, False):
            self.call("plan", "--endpoint", "push", "--reviewer", "codex/example@high", code=2, legacy=legacy)
        self.assertFalse(self.marker.exists())

    def test_nested_or_sandbox_never_accepts_trial(self):
        self.gate("pstack-nm-trial")
        self.env["NM_HOME"] = str(self.home / "pstack-nm-trial")
        for key, route in (("NO_MISTAKES_GATE", "outer-run"), ("SANDBOX_NAME", "host")):
            self.env[key] = "1"
            self.assertEqual(self.call("readiness")["status"], route)
            self.assertIsNone(self.call("build-status")["offer"])
            self.assertEqual(self.call("plan", "--harness", "codex", "--builder", "feature",
                                       "--accept", "abc")["route"], route)
            del self.env[key]
        self.assertFalse(self.marker.exists())

    def test_brief_and_unknown_default(self):
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        self.assertIsNone(self.call("readiness")["policy"]["default"])
        self.assertEqual(self.call("readiness", "--brief-gated")["status"], "required")
        self.call("plan", "--brief-gated", "--endpoint", "pr", code=2)
        self.assertFalse(self.marker.exists())

    def test_upstream_receives_only_the_resolved_reviewer(self):
        self.gate()
        (self.repo / ".agents").mkdir()
        (self.repo / ".agents/anyharness-models.md").write_text(
            "## codex\ntrail-reviewer: reader@medium\ndefault: writer@high")
        self.stock.write_text("""#!/bin/sh
case "$*" in
"help axi run")
    for flag in reviewer reviewer-model reviewer-effort verification-plan caller-restrictions no-publish-intent intent-file skip
    do echo "    --$flag value"; done ;;
"help axi status") echo "    --branch value" ;;
"help export") echo "no-mistakes export --run ID" ;;
"axi status --branch main") echo 'schema: branch-publication.v1
scope:
  repository_id: example
  branch: main
inventory_complete: true
newest_run_id: null
run: null
other_running_run_ids[0]:' ;;
*) touch "$HOME/invoked"; exit 9 ;;
esac
""")
        args = ("plan", "--endpoint", "pr", "--harness", "codex", "--builder", "feature",
                "--upstream-binary", self.call("readiness")["upstream_binary"])
        result = self.call(*args)
        self.assertEqual(result["route"], "gate-candidate")
        self.assertEqual(result["new_run_options"], [
            "--reviewer", "codex", "--reviewer-model", "reader", "--reviewer-effort", "medium", "--no-publish-intent"])
        self.assertEqual(result, self.call(*args, legacy=True))
        self.call(*args, "--reviewer", "codex/other@high", code=2)
        self.call(*args, "--coordinate", "rules", code=2)
        self.assertFalse(self.marker.exists())

    def test_previews_match_and_hold_on_ambiguous_model(self):
        self.gate("pstack-nm-trial")
        self.env["NM_HOME"] = str(self.home / "pstack-nm-trial")
        (self.repo / ".agents").mkdir()
        models = self.repo / ".agents/anyharness-models.md"
        models.write_text("default: writer@high")
        args = ("--harness", "codex", "--builder", "feature")
        preview = self.call("readiness", *args)
        self.assertTrue(preview["models"]["same_model"])
        result = self.call("plan", *args)
        self.assertEqual(result["route"], "trial")
        self.assertEqual(result["profiles"]["pstack"]["builder"], preview["models"]["builder"])
        self.assertNotIn("arguments", result)
        models.write_text("default: writer@high, other@high")
        self.assertIn("issue", self.call("readiness", *args)["models"])
        self.call("plan", *args, code=2)
        self.assertFalse(self.marker.exists())

    def test_linked_checkout_reports_model_drift(self):
        self.gate()
        (self.repo / ".agents").mkdir()
        (self.repo / ".agents/anyharness-models.md").write_text("default: builder@high")
        linked = self.home / "linked"
        self.git("worktree", "add", "-qb", "topic", str(linked))
        self.repo = linked
        result = self.call("readiness", "--harness", "codex", "--builder", "feature")
        self.assertEqual(result["status"], "upstream")
        self.assertTrue(result["linked"])
        self.assertTrue(result["models"]["worktree_differs"])
        self.assertFalse(self.marker.exists())

    def install_launcher(self):
        package = self.home / "portable package"
        self.launcher = package / "bin/pstack-gatekeeper"
        engine = package / "libexec/fixture"
        engine.mkdir(parents=True)
        shutil.copy2(self.stock, engine / self.launcher.name)
        packager = runpy.run_path(str(BUILD / "package-gatekeeper.py"))
        host = os.uname()
        packager["package"](package, engine, "fixture", "0" * 64, (host.sysname, host.machine))
        self.env["XDG_STATE_HOME"] = str(self.home / "state")
        (self.home / "python3").symlink_to(sys.executable)
        for tool in ("git", "touch"):
            executable = shutil.which(tool)
            assert executable
            (self.home / tool).symlink_to(executable)
        self.env["PATH"] = os.pathsep.join([str(self.home), str(self.launcher.parent)])

    def status(self, command="status"):
        def snapshot():
            return {f: f.stat().st_mtime_ns for f in self.home.rglob("*")}

        before = snapshot()
        result = subprocess.run([self.launcher, command], cwd=self.repo, env=self.env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("secret", result.stdout + result.stderr)
        self.assertEqual(before, snapshot())
        return json.loads(result.stdout)

    def test_unpacked_launcher_refuses_inspection(self):
        for command in ("status", "recover"):
            result = subprocess.run([sys.executable, "-IB", BUILD / "bin/pstack-gatekeeper", command],
                                    cwd=self.repo, env=self.env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)["route"], "hold")

    def test_status_without_active_engine_or_skills(self):
        """G2-1 Keep the launcher available for status and recovery without an active engine or skill directory."""
        self.install_launcher()
        self.stock.unlink()
        result = self.status()
        self.assertEqual(result["status"], "off")
        self.assertIsNone(result["owner"])

    def test_linked_status_ignores_search_order(self):
        """G2-2 Require the same owner, no downloads, no daemon start and no writes.
        G2-6 Show the selected gate and affected worktrees in setup and status.
        """
        self.install_launcher()
        self.gate()
        main = self.repo
        linked = self.home / "linked project"
        self.git("worktree", "add", "-qb", "feature", str(linked))
        self.repo = linked
        shutil.copy2(self.stock, self.launcher.parent)
        result = self.status()
        self.assertEqual(result["owner"], "upstream")
        self.assertEqual(result["status"], "upstream")
        self.assertCountEqual(result["worktrees"], [str(main), str(linked)])
        recovery = self.status("recover")
        self.assertEqual(recovery["owner"], "upstream")
        self.env["PATH"] = os.pathsep.join([str(self.launcher.parent), str(self.home)])
        self.assertEqual(self.status("recover"), recovery)
        self.assertEqual(self.status(), result)
        self.assertFalse(self.marker.exists())
        override = self.home / "topic-config"
        self.git("config", "--file", str(override), "remote.no-mistakes.pushurl", str(self.home / "other"))
        self.git("config", "includeIf.onbranch:feature.path", str(override))
        for self.repo in (main, linked):
            for command in ("status", "recover"):
                conflict = self.status(command)
                self.assertEqual(conflict["status"], "conflict")
                self.assertIsNone(conflict["owner"])
                self.assertCountEqual(conflict["worktrees"], result["worktrees"])

    def test_status_missing_or_replaced_managed_remote(self):
        """G2-3 Keep existing status codes and muted offers."""
        self.install_launcher()
        key = hashlib.sha256(os.fsencode(self.repo / ".git")).hexdigest()[:16]
        state = self.home / "state/pstack/nm" / key
        state.mkdir(parents=True)
        (state / "registered").touch()
        readiness = self.call("readiness")
        self.assertEqual(readiness["status"], "conflict")
        self.assertNotIn("recovery", readiness)
        for home in (None, ".no-mistakes", "pstack-nm-trial"):
            if home:
                self.gate(home)
                self.env["NM_HOME"] = str(self.home / home)
            for command in ("status", "recover"):
                with self.subTest(home=home, command=command):
                    result = self.status(command)
                    self.assertEqual(result["status"], "conflict")
                    self.assertIsNone(result["owner"])
                    self.assertIsNone(result["offer"])
                    self.assertIn("remote", result["reason"])
                    self.assertIn("restore", result["reason"])
                    if command == "recover":
                        self.assertIn("restore", result["next"])
            if home:
                self.git("remote", "remove", "no-mistakes")

        self.git("remote", "add", "pstack-gatekeeper", self.home / "isolated.git")
        readiness = self.call("readiness")
        self.assertEqual(readiness["status"], "conflict")
        reason = readiness["reason"]
        self.assertIn("--launcher", reason)
        self.assertIn("recover", reason)
        self.assertNotIn("restore", reason.lower())
        for command in ("status", "recover"):
            result = self.status(command)
            self.assertEqual(result["status"], "conflict")
            self.assertIsNone(result["owner"])
            self.assertEqual(result["reason"], reason)
            if command == "recover":
                self.assertEqual(result["next"], reason)

    def test_status_muted_offers(self):
        """G2-4 Keep existing status codes and muted offers."""
        self.install_launcher()
        self.git("config", "--local", "pstack.noMistakesOffer", "false")
        result = self.status()
        self.assertEqual(result["status"], "off")
        self.assertIsNone(result["offer"])

    def test_status_with_committed_policy(self):
        """G2-5 Installation, upgrades and status checks never enroll a clone or regenerate policy."""
        self.install_launcher()
        path = self.repo / ".no-mistakes.yaml"
        path.write_text("pr: {}\n")
        self.git("add", path.name)
        self.git("-c", "user.name=test", "-c", "user.email=gate-fixture", "commit", "-qm", "policy")
        self.assertEqual(self.status()["status"], "required")
        self.assertEqual(path.read_text(), "pr: {}\n")

    def test_status_separate_clone(self):
        """G2-7 Separate clones of the same origin choose independently."""
        self.install_launcher()
        self.gate()
        origin = self.git("remote", "get-url", "origin")
        clone = self.home / "separate"
        self.git("clone", "-q", str(self.repo), str(clone))
        self.repo = clone
        self.git("remote", "set-url", "origin", origin)
        result = self.status()
        self.assertIsNone(result["owner"])
        self.assertEqual(result["status"], "off")

    def test_trial_and_nested_status(self):
        """G2-14 Keep existing status codes and muted offers."""
        self.install_launcher()
        self.gate("pstack-nm-trial")
        self.assertEqual(self.status()["status"], "conflict")
        self.env["NM_HOME"] = str(self.home / "pstack-nm-trial")
        self.assertEqual(self.status()["status"], "trial")
        self.env["NO_MISTAKES_GATE"] = "1"
        result = self.status()
        self.assertEqual(result["status"], "outer-run")
        self.assertIsNone(result["offer"])
        self.assertFalse(self.marker.exists())
