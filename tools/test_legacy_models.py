import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "skills/setup-pstack/scripts/legacy-models.py"


class LegacyModels(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.project = self.home / "repo"
        self.project.mkdir()

    def invoke(self, *args, error=False):
        result = subprocess.run(
            [sys.executable, "-IB", SCRIPT, *args], cwd=self.project,
            env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
            capture_output=True, text=True,
        )
        if error:
            self.assertNotEqual(result.returncode, 0)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def models(self, root):
        directory = root / ".agents"
        directory.mkdir()
        old = directory / "pstack-models.md"
        old.write_text("## codex\ntrail reviewer: custom@high\n")
        return old, directory / "anyharness-models.md"

    def test_fresh_install_writes_nothing(self):
        self.assertEqual(self.invoke(), {"user": None, "project": None})
        self.assertEqual(list(self.home.iterdir()), [self.project])
        self.assertEqual(list(self.project.iterdir()), [])

    def test_archive_only_reviewed_scope_and_rerun(self):
        user, _ = self.models(self.home)
        old, current = self.models(self.project)
        current.write_text("## codex\ntrail-reviewer: custom@high\n")
        before = old.read_bytes(), current.read_bytes()
        report = self.invoke()
        self.assertIsNone(report["user"]["current"])
        self.assertEqual(report["project"]["current"], str(current))
        args = "--archive", "project", "--digest", report["project"]["digest"]
        backup = Path(self.invoke(*args)["archived"])
        self.assertEqual((backup.read_bytes(), current.read_bytes()), before)
        self.assertFalse(old.exists())
        self.assertTrue(user.exists())
        self.assertIsNone(self.invoke()["project"])
        self.assertIsNone(self.invoke(*args)["archived"])

    def test_refuse_missing_replacement_changed_source_and_backup_collision(self):
        old, current = self.models(self.home)
        row = self.invoke()["user"]
        args = "--archive", "user", "--digest", row["digest"]
        self.assertIn("replacement", self.invoke(*args, error=True))
        current.write_text("default: inherit-parent\n")
        original = old.read_bytes()
        old.write_text("routine: custom@medium\n")
        self.assertIn("changed", self.invoke(*args, error=True))
        self.assertEqual(old.read_text(), "routine: custom@medium\n")
        old.write_bytes(original)
        backup = Path(row["backup"])
        backup.write_text("earlier choices")
        self.invoke(*args, error=True)
        self.assertEqual(backup.read_text(), "earlier choices")
        self.assertEqual(old.read_bytes(), original)

    def test_leave_linked_files_alone(self):
        old, current = self.models(self.home)
        current.symlink_to(old)
        self.assertIn("linked", self.invoke(error=True))
        self.assertTrue(current.is_symlink())
        self.assertTrue(old.is_file())

    def test_editor_save_during_archive_survives(self):
        old, current = self.models(self.home)
        current.write_text("default: inherit-parent\n")
        reviewed = old.read_bytes()
        row = self.invoke()["user"]
        backup = Path(row["backup"])
        edit = old.with_name("editor.tmp")
        edit.write_text("newer settings")
        link = os.link

        def save_after_link(source, destination, **kwargs):
            link(source, destination, **kwargs)
            if destination == backup:
                edit.replace(old)

        archive = runpy.run_path(str(SCRIPT))["archive"]
        with patch.object(os, "link", save_after_link):
            archive(row, row["digest"])
        self.assertEqual(backup.read_bytes(), reviewed)
        self.assertEqual(old.read_text(), "newer settings")

    def test_recheck_file_moved_after_inspection(self):
        old, current = self.models(self.home)
        current.write_text("default: inherit-parent\n")
        row = self.invoke()["user"]
        old.write_text("unreviewed edit")
        with self.assertRaisesRegex(ValueError, "changed"):
            runpy.run_path(str(SCRIPT))["archive"](row, row["digest"])
        self.assertEqual(old.read_text(), "unreviewed edit")
        self.assertFalse(Path(row["backup"]).exists())

    def test_concurrent_backup_and_save_leave_all_versions_recoverable(self):
        old, current = self.models(self.home)
        current.write_text("default: inherit-parent\n")
        reviewed = old.read_bytes()
        row = self.invoke()["user"]
        backup = Path(row["backup"])
        link = os.link

        def competing_writes(source, destination, **kwargs):
            if destination == backup:
                backup.write_text("other backup")
                old.write_text("new save")
            link(source, destination, **kwargs)

        archive = runpy.run_path(str(SCRIPT))["archive"]
        with patch.object(os, "link", competing_writes), self.assertRaisesRegex(ValueError, "retained at") as error:
            archive(row, row["digest"])
        retained = Path(str(error.exception).split("retained at ")[1])
        self.assertEqual(retained.read_bytes(), reviewed)
        self.assertEqual(old.read_text(), "new save")
        self.assertEqual(backup.read_text(), "other backup")
