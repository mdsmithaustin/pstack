import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


PROBE = Path(__file__).resolve().parents[1] / "skills/anyharness/scripts/check-tools.py"
FLAG = "CLAUDE_CODE_ENABLE_TODO_TOOLS"
CANARY = "synthetic-unrelated-setting-70931"


class ToolSettingsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.project = self.root / "project"
        self.bin = self.root / "bin"
        for path in (self.home, self.project, self.bin):
            path.mkdir()
        self.env = {
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "PATH": str(self.bin),
        }
        if os.name == "nt":
            self.env.update({"SystemRoot": os.environ["SystemRoot"], "PATHEXT": ".CMD"})

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")

    def run_probe(self, harness, expected, *, command=None, codex_call=True):
        result = subprocess.run(
            command if command is not None else [sys.executable, str(PROBE), harness],
            cwd=self.project,
            env=self.env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.splitlines(), expected)
        if harness == "codex":
            self.assertFalse((self.project / "codex.calls").exists(), "Project-local Codex launcher was executed")
            calls = self.bin / "codex.calls"
            if codex_call:
                self.assertEqual(calls.read_bytes(), b"2\nfeatures\nlist\n")
                calls.unlink()
            else:
                self.assertFalse(calls.exists())

    def test_claude_environment(self):
        self.env[FLAG] = "1"
        self.env["UNRELATED_TOKEN"] = CANARY
        self.run_probe("claude", [f"{FLAG} on"])

    def test_claude_settings_sources(self):
        for path in (
            self.home / ".claude/settings.json",
            self.project / ".claude/settings.json",
            self.project / ".claude/settings.local.json",
        ):
            with self.subTest(path=path.name):
                for settings in (
                    {"UNRELATED_TOKEN": CANARY},
                    {"env": {"UNRELATED_TOKEN": CANARY}},
                ):
                    self.write(path, json.dumps(settings))
                    self.run_probe("claude", [f"{FLAG} off"])
                self.write(path, json.dumps({"env": {FLAG: "1", "UNRELATED_TOKEN": CANARY}}))
                self.run_probe("claude", [f"{FLAG} on"])
                path.unlink()
        self.run_probe("claude", [f"{FLAG} off"])

    def test_claude_malformed_and_off_settings(self):
        home = self.home / ".claude/settings.json"
        local = self.project / ".claude/settings.local.json"
        self.write(home, '{"env": {"UNRELATED_TOKEN": "' + CANARY + '",')
        self.run_probe("claude", [f"{FLAG} unknown"])
        self.write(local, json.dumps({"env": {FLAG: "1"}}))
        self.run_probe("claude", [f"{FLAG} on"])
        local.unlink()
        self.write(home, json.dumps({"env": {FLAG: "0", "UNRELATED_TOKEN": CANARY}}))
        self.run_probe("claude", [f"{FLAG} off"])
        self.write(home, json.dumps({"env": CANARY}))
        self.run_probe("claude", [f"{FLAG} unknown"])

    def test_claude_invalid_settings_sources(self):
        home = self.home / ".claude/settings.json"
        project = self.project / ".claude/settings.json"
        local = self.project / ".claude/settings.local.json"
        for path, independent in ((home, local), (project, home), (local, home)):
            with self.subTest(path=path):
                for constant in ("NaN", "Infinity", "-Infinity"):
                    with self.subTest(constant=constant):
                        self.write(path, f'{{"env": {{"{FLAG}": "1"}}, "unrelated": {constant}, "token": "{CANARY}"}}')
                        self.run_probe("claude", [f"{FLAG} unknown"])
                self.write(independent, json.dumps({"env": {FLAG: "1"}}))
                self.run_probe("claude", [f"{FLAG} on"])
                independent.unlink()
                path.unlink()

                path.mkdir()
                self.run_probe("claude", [f"{FLAG} unknown"])
                self.write(independent, json.dumps({"env": {FLAG: "1"}}))
                self.run_probe("claude", [f"{FLAG} on"])
                independent.unlink()
                path.rmdir()

    def stub_codex(self, output, exit_code=0, *, directory=None):
        directory = self.bin if directory is None else directory
        script = directory / "codex-stub.py"
        self.write(script, (
            "from pathlib import Path\n"
            "import sys\n"
            "args = [str(len(sys.argv) - 1), *sys.argv[1:]]\n"
            "with Path(__file__).with_name('codex.calls').open('ab') as calls:\n"
            "    calls.write(('\\n'.join(args) + '\\n').encode('utf-8'))\n"
            f"print({output!r})\n"
            f"print({CANARY!r}, file=sys.stderr)\n"
            f"sys.exit({exit_code})\n"
        ))
        if os.name == "nt":
            self.write(directory / "codex.cmd", f'@echo off\r\n"{sys.executable}" "{script}" %*\r\nexit /b %errorlevel%\r\n')
        else:
            stub = directory / "codex"
            self.write(stub, f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))} "$@"\n')
            stub.chmod(0o700)

    def test_codex_resolved_shim(self):
        output = f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}"
        self.stub_codex(output)
        self.stub_codex(output, directory=self.project)
        self.env["PATH"] = ";".join(("", str(self.root / "missing"), str(self.bin), ""))
        self.env["PATHEXT"] = ".exe;.cmd"
        command = None
        if os.name != "nt":
            for directory in (self.bin, self.project):
                (directory / "codex").rename(directory / "codex.cmd")
            command = [sys.executable, "-c", (
                "import runpy, shutil, sys\n"
                "from unittest.mock import patch\n"
                "probe = sys.argv[1]\n"
                "sys.argv = [probe, 'codex']\n"
                "main = runpy.run_path(probe)['main']\n"
                "with (\n"
                "    patch('sys.platform', 'win32'),\n"
                "    patch('os.pathsep', ';'),\n"
                "    patch('shutil._win_path_needs_curdir', return_value=True, create=True),\n"
                "):\n"
                "    main()\n"
            ), str(PROBE)]
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"], command=command)
        (self.bin / "codex.cmd").unlink()
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"], command=command, codex_call=False)
        del self.env["PATH"]
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"], command=command, codex_call=False)

    def test_codex_missing_launcher(self):
        self.write(self.home / ".codex/config.toml", "[tools.update_plan]\nenabled = true\n")
        self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 unknown", "multi_agent unknown"], codex_call=False)

    def test_codex_plan_and_features(self):
        config = self.home / ".codex/config.toml"
        self.write(config, f'unrelated = "{CANARY}"\n[tools.update_plan]\nenabled = true\n')
        self.stub_codex(f"unrelated experimental {CANARY}\nmulti_agent_v2 stable false\nmulti_agent stable true")
        self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 off", "multi_agent on"])

        override = self.root / "override"
        self.env["CODEX_HOME"] = str(override)
        self.write(override / "config.toml", f'unrelated = "{CANARY}"\ntools.update_plan.enabled = false\n')
        self.stub_codex(f"multi_agent_v2 under development true\nmulti_agent stable true\n{CANARY}")
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent on"])
        (override / "config.toml").unlink()
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent on"])

    def test_codex_missing_plan_key(self):
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        default_home = self.home / ".codex"
        for config_home in (default_home, self.root / "override"):
            if config_home != default_home:
                self.write(default_home / "config.toml", "[tools.update_plan]\nenabled = true\n")
                self.env["CODEX_HOME"] = str(config_home)
            for section in ("", "[tools]\n", "[tools.update_plan]\n"):
                with self.subTest(config_home=config_home, section=section):
                    self.write(config_home / "config.toml", f'{section}unrelated = "{CANARY}"\n')
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"])

    def test_codex_malformed_and_failed_features(self):
        config = self.home / ".codex/config.toml"
        self.write(config, f'unrelated = "{CANARY}\n')
        self.stub_codex(f"multi_agent_v2 stable true\n{CANARY}", exit_code=1)
        self.run_probe("codex", ["tools.update_plan.enabled unknown", "multi_agent_v2 unknown", "multi_agent unknown"])
        self.write(config, "[tools.update_plan]\nenabled = true\n")
        self.stub_codex(f"multi_agent_v2 experimental {CANARY}")
        self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 unknown", "multi_agent unknown"])
        self.write(config, f'[tools.update_plan]\nenabled = "{CANARY}"\n')
        self.run_probe("codex", ["tools.update_plan.enabled unknown", "multi_agent_v2 unknown", "multi_agent unknown"])

    def test_codex_invalid_config_sources(self):
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        for config_home in (self.home / ".codex", self.root / "override"):
            with self.subTest(config_home=config_home):
                if config_home != self.home / ".codex":
                    self.env["CODEX_HOME"] = str(config_home)
                config = config_home / "config.toml"
                self.write(config, f'unrelated = "{CANARY}"\r[tools.update_plan]\renabled = true\n')
                self.run_probe("codex", ["tools.update_plan.enabled unknown", "multi_agent_v2 on", "multi_agent off"])
                self.write(config, f'unrelated = "{CANARY}"\r\n[tools.update_plan]\r\nenabled = true\r\n')
                self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 on", "multi_agent off"])
                config.unlink()
                config.mkdir()
                self.run_probe("codex", ["tools.update_plan.enabled unknown", "multi_agent_v2 on", "multi_agent off"])
                config.rmdir()


if __name__ == "__main__":
    unittest.main()
