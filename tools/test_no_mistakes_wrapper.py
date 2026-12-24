import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/poteto-mode/scripts/no-mistakes.py"
spec = importlib.util.spec_from_file_location("nm_trial", SCRIPT)
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


class TrialTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.user = self.root / "user"
        self.project = self.root / "checkout"
        self.home = self.root / "pstack-nm-trial"
        self.gate = self.home / "repos" / "trial.git"
        self.gate.mkdir(parents=True)
        self.args = argparse.Namespace(endpoint="trial", upstream_binary=None, reviewer=None, brief_gated=False,
                                       harness="codex", provider=None, builder="feature", parent=None, reuse_docs=False, coordinate=None, accept=None)
        self.write(self.user, """review: ignored
## codex
feature, refactoring: builder@high
trail-reviewer: claude/reader@medium
default: writer@low
## grok
default: other@high""")

    def repository(self, brief):
        return dict(root=str(self.project), gate=str(self.gate), main=str(self.project),
                    linked=False, head="h", branch="topic", status="trial")

    def write(self, root, text):
        path = root / trial.MODELS
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")

    def selection(self):
        return trial.profiles(self.project, self.user, "trial", self.args)

    def test_project_then_user_by_role_and_default(self):
        self.write(self.project, "feature: custom@medium\n## grok\nfeature: wrong@high")
        pin = self.selection()
        self.assertEqual((pin["agent"], pin["model"], pin["effort"]), ("claude", "reader", "medium"))
        self.assertEqual(pin["pstack"]["builder"]["model"], "custom")
        self.assertEqual(pin["pstack"]["prose"]["model"], "writer")
        self.args.builder = "refactoring"
        self.assertEqual(self.selection()["pstack"]["builder"]["model"], "builder")

    def test_multiharness_and_inheritance(self):
        self.args.harness = "hermes"
        self.write(self.project, "## hermes\nfeature: grok/a/b@high\ntrail-reviewer: reader@high")
        with self.assertRaises(ValueError):
            self.selection()
        self.args.provider = "codex"
        with self.assertRaises(ValueError):
            self.selection()
        self.args.parent = "session@medium"
        pin = self.selection()
        self.assertEqual(pin["pstack"]["builder"], dict(agent="grok", model="a/b", effort="high"))
        self.assertEqual(pin["pstack"]["prose"]["model"], "session")

    def test_does_not_guess_or_fan_out(self):
        for arm in ("a@high, b@medium", "a@high\nfeature: b@high", "custom/a@low", "codex/a",
                    "pi/a@high", "a@ultra", "a", "-a@high", "../a@high", "codex/a//b@low", ""):
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                self.write(self.project, "feature: " + arm)
                self.selection()

    def test_only_reviewed_disposable_plan_returns_arguments(self):
        with (patch.object(trial, "runtime", return_value=self.root),
              patch.object(trial, "pilot_repository", side_effect=self.repository),
              patch.object(Path, "home", return_value=self.user),
              patch.dict(os.environ, {"NM_HOME": str(self.home)}, clear=True),
              patch.object(trial.subprocess, "run") as run):
            plan = trial.plan(self.args)
            self.assertNotIn("arguments", plan)
            run.assert_not_called()
            self.args.accept = plan["digest"]
            with self.assertRaises(ValueError):
                trial.plan(self.args)
            (self.root / "no-mistakes").touch()
            flag, raw = trial.plan(self.args)["arguments"]
            self.assertEqual(flag, "--pstack-profiles")
            self.assertEqual(json.loads(raw), plan["profiles"])
            self.assertEqual(run.call_args.args[0][1:], ["pstack-check", raw])
            with patch.dict(os.environ, {"NM_HOME": str(self.user)}), self.assertRaises(ValueError):
                trial.plan(self.args)
            self.write(self.project, "feature: changed@high")
            with self.assertRaises(ValueError):
                trial.plan(self.args)
            self.args.accept = None
            self.args.accept = trial.plan(self.args)["digest"]
            self.project = self.root / "another"
            self.write(self.project, "feature: changed@high")
            with self.assertRaises(ValueError):
                trial.plan(self.args)

    def test_opt_ins_are_bound_to_this_gate_and_original_restrictions(self):
        (self.root / "no-mistakes").touch()
        doc = self.home / "pstack-docs/trial.json"
        doc.parent.mkdir()
        doc.write_text('{"repo":"trial"}')
        rules = self.root / "rules"
        rules.write_bytes(b"Only local targets.\r\n")
        with (patch.object(trial, "runtime", return_value=self.root),
              patch.object(trial, "pilot_repository", side_effect=self.repository),
              patch.object(Path, "home", return_value=self.user),
              patch.dict(os.environ, {"NM_HOME": str(self.home)}, clear=True),
              patch.object(trial.subprocess, "run")):
            original = trial.plan(self.args)
            self.assertNotIn("documentation", original)
            self.assertNotIn("coordination", original)
            self.args.reuse_docs, self.args.coordinate = True, rules
            preview = trial.plan(self.args)
            self.assertFalse(list(self.home.glob("caller-*")))
            self.assertNotEqual(original["digest"], preview["digest"])
            self.args.accept = preview["digest"]
            _, raw, flag, path = trial.plan(self.args)["arguments"]
            self.assertEqual(flag, "--caller-restrictions")
            self.assertEqual(json.loads(raw)["pstack"]["repo"], "trial")
            self.assertEqual(Path(path).read_bytes(), rules.read_bytes() + b"\n\n" + preview["coordination"].encode())
            doc.write_text('{"repo":"trial","review":null}')
            with self.assertRaises(ValueError):
                trial.plan(self.args)
            doc.write_text('{"repo":"trial"}')
            rules.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                trial.plan(self.args)
            self.args.accept = None
            doc.write_text('{"repo":"different"}')
            with self.assertRaises(ValueError):
                trial.plan(self.args)

    def test_invalid_caller_restrictions_never_get_replaced(self):
        path = self.root / "restrictions"
        for invalid in (b"", b"  ", b"a\x00b", b"\xff", b"a"*16384):
            path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                trial.coordinated_restrictions(path)

    def test_digest_precedes_extraction_and_cache_hit_never_downloads(self):
        archive = self.root / "source.tar.gz"
        archive.write_bytes(b"wrong download")
        with self.assertRaisesRegex(ValueError, "digest"):
            trial.unpack(archive, self.root)
        with patch.object(trial, "runtime", return_value=self.root), patch.object(trial.subprocess, "run") as run:
            binary = self.root / "no-mistakes"
            binary.touch(mode=0o600)
            with self.assertRaisesRegex(ValueError, "cache"):
                trial.prepare()
            binary.chmod(0o700)
            self.assertEqual(trial.prepare(), binary)
            binary.unlink()
            binary.symlink_to(archive)
            with self.assertRaisesRegex(ValueError, "cache"):
                trial.prepare()
            run.assert_not_called()
