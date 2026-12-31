#!/usr/bin/env python3
import io
import os
import subprocess
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import update_skill_ci

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = (ROOT / ".skill-ci.toml").read_bytes().decode()
CURRENT = tomllib.loads(SETTINGS)["version"]


def pinned(version):
    return SETTINGS.replace(f'version = "{CURRENT}"', f'version = "{version}"', 1)


def tag_lines(*tags):
    return [f"{index:040x}\trefs/tags/{tag}" for index, tag in enumerate(tags)]


class UpdateSkillCi(unittest.TestCase):
    def run_update(self, text, tags=(), error=None):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / ".skill-ci.toml"
            config.write_bytes(text.encode())
            outputs = Path(directory) / "outputs"
            outputs.touch()
            refs = mock.patch("check_external_pins.refs", side_effect=error, return_value=tag_lines(*tags))
            with refs as lookup, mock.patch.dict(os.environ, {"GITHUB_OUTPUT": str(outputs)}), \
                    redirect_stdout(io.StringIO()) as stdout:
                status = update_skill_ci.main(config)
            lookup.assert_called_once_with("mdsmithaustin/skill-ci", "refs/tags/v*")
            return status, config.read_bytes().decode(), outputs.read_text(), stdout.getvalue()

    def test_newer_release_changes_only_the_version_string(self):
        status, text, outputs, _ = self.run_update(pinned("v1.6.0"), ["v1.5.0", "v1.6.0", "v1.7.0"])
        self.assertEqual(status, 0)
        self.assertEqual(text, pinned("v1.7.0"))
        self.assertEqual(outputs, "previous=v1.6.0\nversion=v1.7.0\n")

    def test_scheduled_check_proposes_the_next_release(self):
        status, text, outputs, _ = self.run_update(pinned("v1.7.0"), ["v1.7.0", "v1.8.0"])
        self.assertEqual(status, 0)
        self.assertEqual(text, pinned("v1.8.0"))
        self.assertEqual(outputs, "previous=v1.7.0\nversion=v1.8.0\n")

    def test_current_release_proposes_nothing(self):
        status, text, outputs, _ = self.run_update(pinned("v1.7.0"), ["v1.6.0", "v1.7.0"])
        self.assertEqual((status, text, outputs), (0, pinned("v1.7.0"), ""))

    def test_tags_compare_numerically_and_skip_prereleases(self):
        status, text, _, _ = self.run_update(
            pinned("v1.7.0"), ["v1.9.0", "v1.10.0", "v1.11.0-rc.1", "v2", "v1.10.0^{}"])
        self.assertEqual(status, 0)
        self.assertEqual(text, pinned("v1.10.0"))

    def test_never_moves_the_pin_backwards(self):
        status, text, outputs, _ = self.run_update(pinned("v1.7.0"), ["v1.6.0"])
        self.assertEqual((status, text, outputs), (0, pinned("v1.7.0"), ""))

    def test_preserves_comments_spacing_and_line_endings(self):
        text = '# keep\r\nversion  =  "v1.7.0"  # pin\r\nskills_dir = "skills"\r\n'
        status, updated, _, _ = self.run_update(text, ["v1.8.0"])
        self.assertEqual(status, 0)
        self.assertEqual(updated, '# keep\r\nversion  =  "v1.8.0"  # pin\r\nskills_dir = "skills"\r\n')

    def test_refuses_a_change_beyond_the_version_line(self):
        text = 'version = "v1.7.0"\nnote = """\nversion = "v1.7.0"\n"""\n'
        status, updated, outputs, stdout = self.run_update(text, ["v1.8.0"])
        self.assertEqual((status, updated, outputs), (1, text, ""))
        self.assertIn("::error::", stdout)

    def test_lookup_failures_fail_visibly_without_changes(self):
        for error in (subprocess.CalledProcessError(2, "git"), subprocess.TimeoutExpired("git", 30), OSError("offline")):
            with self.subTest(error=type(error).__name__):
                status, text, outputs, stdout = self.run_update(pinned("v1.7.0"), error=error)
                self.assertEqual((status, text, outputs), (1, pinned("v1.7.0"), ""))
                self.assertIn("::error::skill-ci update failed", stdout)

    def test_no_stable_tag_fails_visibly(self):
        status, text, _, stdout = self.run_update(pinned("v1.7.0"), ["v1.8.0-rc.1"])
        self.assertEqual((status, text), (1, pinned("v1.7.0")))
        self.assertIn("::error::", stdout)


if __name__ == "__main__":
    unittest.main()
