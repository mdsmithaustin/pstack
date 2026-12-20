import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


PROBE = Path(__file__).resolve().parents[1] / "skills/anyharness/scripts/check-tools.py"
FLAG = "CLAUDE_CODE_ENABLE_TODO_TOOLS"
CANARY = "synthetic-unrelated-setting-70931"
APPROVED_COMMANDS = (
    ("codex-enable-multi-agent-v2", ("features", "enable", "multi_agent_v2")),
    ("codex-disable-multi-agent", ("features", "disable", "multi_agent")),
)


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
        self.expected_launcher_path = None
        if os.name == "nt":
            self.env.update({"SystemRoot": os.environ["SystemRoot"], "PATHEXT": ".CMD"})

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")

    def run_probe(
        self, action, expected, *, windows=False, codex_args=("features", "list"),
        returncode=0, home_error=None, cwd=None, launcher=None, launcher_dir=None, default_path=None,
        junction_error=None, simulate_cmd=None, system_identity=None, timeout=None, resolved_home=None,
    ):
        probe_args = [action]
        if launcher is not None:
            probe_args.extend(("--codex-launcher", str(launcher)))
        command = [sys.executable, "-I", str(PROBE), *probe_args]
        simulate_windows = windows and os.name != "nt"
        if simulate_windows or home_error is not None or resolved_home is not None or default_path is not None or junction_error is not None or simulate_cmd is not None or system_identity is not None:
            command = [sys.executable, "-I", "-c", (
                "import json, os, runpy, shutil, subprocess, sys\n"
                "from contextlib import ExitStack\n"
                "from pathlib import Path\n"
                "from unittest.mock import patch\n"
                "probe, windows, home_error, resolved_home, canary, default_path, junction_error, simulate_cmd, system_identity, *probe_args = sys.argv[1:]\n"
                "sys.argv = [probe, *probe_args]\n"
                "main = runpy.run_path(probe)['main']\n"
                "with ExitStack() as patches:\n"
                "    if windows:\n"
                "        patches.enter_context(patch('sys.platform', 'win32'))\n"
                "        patches.enter_context(patch('os.pathsep', ';'))\n"
                "        patches.enter_context(patch('shutil._win_path_needs_curdir', return_value=True, create=True))\n"
                "    if home_error:\n"
                "        error = {'RuntimeError': RuntimeError, 'KeyError': KeyError}[home_error](canary)\n"
                "        patches.enter_context(patch('pathlib.Path.home', side_effect=error))\n"
                "    if resolved_home:\n"
                "        patches.enter_context(patch('pathlib.Path.home', return_value=Path(resolved_home)))\n"
                "    if default_path:\n"
                "        patches.enter_context(patch('os.defpath', default_path))\n"
                "    if junction_error:\n"
                "        readlink = os.readlink\n"
                "        def legacy_readlink(path):\n"
                "            if os.path.normcase(path) == os.path.normcase(junction_error):\n"
                "                raise ValueError(canary)\n"
                "            return readlink(path)\n"
                "        patches.enter_context(patch('os.readlink', side_effect=legacy_readlink))\n"
                "    if simulate_cmd:\n"
                "        run = subprocess.run\n"
                "        launcher = os.path.join(os.path.dirname(simulate_cmd), 'codex.cmd')\n"
                "        def run_cmd(args, **kwargs):\n"
                "            if os.path.samefile(args[0], launcher):\n"
                "                args = [simulate_cmd, *args[1:]]\n"
                "            return run(args, **kwargs)\n"
                "        patches.enter_context(patch('subprocess.run', side_effect=run_cmd))\n"
                "    if system_identity:\n"
                "        patches.enter_context(patch('os.uname', return_value=json.loads(system_identity), create=True))\n"
                "    sys.exit(main())\n"
            ), str(PROBE), "1" if simulate_windows else "", home_error.__name__ if home_error else "",
                str(resolved_home) if resolved_home is not None else "", CANARY,
                str(default_path) if default_path is not None else "", str(junction_error) if junction_error is not None else "",
                str(simulate_cmd) if simulate_cmd is not None else "", json.dumps(system_identity) if system_identity is not None else "", *probe_args]
        cwd = self.project if cwd is None else cwd
        result = subprocess.run(
            command,
            cwd=cwd,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
        self.assertEqual(result.returncode, returncode)
        self.assertNotIn(CANARY, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.splitlines(), expected)
        if action != "claude":
            self.assertFalse((self.project / "codex.calls").exists(), "Project-local Codex launcher was executed")
            launcher_dir = self.bin if launcher_dir is None else launcher_dir
            calls = launcher_dir / "codex.calls"
            lookup = launcher_dir / "codex.lookup"
            if codex_args is not None:
                expected_call = "\n".join((str(len(codex_args)), *codex_args)) + "\n"
                self.assertEqual(calls.read_bytes(), expected_call.encode("utf-8"))
                calls.unlink()
                received = json.loads(lookup.read_text(encoding="utf-8"))
                restriction = "1" if windows or os.name == "nt" else self.env.get("NODEFAULTCURRENTDIRECTORYINEXEPATH")
                self.assertEqual(received["restriction"], restriction)
                expected_path = self.env.get("PATH") if self.expected_launcher_path is None else self.expected_launcher_path
                self.assertEqual(received["path"], expected_path)
                self.assertTrue(Path(received["cwd"]).samefile(cwd))
                lookup.unlink()
            else:
                self.assertFalse(calls.exists())
                self.assertFalse(lookup.exists())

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

    def test_windows_claude_profile_home(self):
        profile = self.root / "profile"
        self.env["USERPROFILE"] = str(profile)
        home_settings = self.home / ".claude/settings.json"
        profile_settings = profile / ".claude/settings.json"
        enabled = json.dumps({"env": {FLAG: "1", "UNRELATED_TOKEN": CANARY}})
        disabled = json.dumps({"env": {FLAG: "0", "UNRELATED_TOKEN": CANARY}})
        self.write(home_settings, disabled)
        self.write(profile_settings, enabled)
        if os.name != "nt":
            self.run_probe("claude", [f"{FLAG} off"])
        self.run_probe("claude", [f"{FLAG} on"], windows=True)

        self.write(home_settings, enabled)
        self.write(profile_settings, disabled)
        self.run_probe("claude", [f"{FLAG} off"], windows=True)
        for name in ("settings.json", "settings.local.json"):
            config = self.project / ".claude" / name
            self.write(config, enabled)
            self.run_probe("claude", [f"{FLAG} on"], windows=True)
            config.unlink()
        self.env[FLAG] = "1"
        self.run_probe("claude", [f"{FLAG} on"], windows=True)
        del self.env[FLAG]

    def test_windows_codex_profile_home(self):
        profile = self.root / "profile"
        self.env["USERPROFILE"] = str(profile)
        self.write(self.home / ".codex/config.toml", "[tools.update_plan]\nenabled = false\n")
        self.write(profile / ".codex/config.toml", "[tools.update_plan]\nenabled = true\n")
        output = f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}"
        if os.name != "nt":
            self.stub_codex(output)
            self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"])
        self.stub_windows_codex(output)
        self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 on", "multi_agent off"], windows=True)
        override = self.root / "override"
        self.env["CODEX_HOME"] = str(override)
        self.write(override / "config.toml", "[tools.update_plan]\nenabled = false\n")
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"], windows=True)

    def test_claude_unresolved_home(self):
        del self.env["HOME"]
        del self.env["USERPROFILE"]
        for error in (RuntimeError, KeyError):
            with self.subTest(error=error.__name__):
                self.run_probe("claude", [f"{FLAG} unknown"], home_error=error)
                for name in ("settings.json", "settings.local.json"):
                    config = self.project / ".claude" / name
                    self.write(config, json.dumps({"env": {FLAG: "1", "UNRELATED_TOKEN": CANARY}}))
                    self.run_probe("claude", [f"{FLAG} on"], home_error=error)
                    config.unlink()
                self.env[FLAG] = "1"
                self.run_probe("claude", [f"{FLAG} on"], home_error=error)
                del self.env[FLAG]

    def test_codex_unresolved_home(self):
        del self.env["HOME"]
        del self.env["USERPROFILE"]
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        override = self.root / "override"
        self.write(override / "config.toml", "[tools.update_plan]\nenabled = true\n")
        for error in (RuntimeError, KeyError):
            with self.subTest(error=error.__name__):
                self.run_probe("codex", ["tools.update_plan.enabled unknown", "multi_agent_v2 on", "multi_agent off"], home_error=error)
                self.env["CODEX_HOME"] = str(override)
                self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 on", "multi_agent off"], home_error=error)
                del self.env["CODEX_HOME"]

    @unittest.skipIf(os.name == "nt", "Empty HOME resolution requires POSIX")
    def test_empty_posix_home(self):
        self.env["HOME"] = ""
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        features = ["multi_agent_v2 on", "multi_agent off"]
        self.run_probe("claude", [f"{FLAG} unknown"], resolved_home=self.home)
        self.run_probe("codex", ["tools.update_plan.enabled unknown", *features], resolved_home=self.home)

        claude_enabled = json.dumps({"env": {FLAG: "1"}, "unrelated": CANARY})
        self.write(self.home / ".claude/settings.json", claude_enabled)
        self.write(self.home / ".codex/config.toml", f'unrelated = "{CANARY}"\n[tools.update_plan]\nenabled = true\n')

        self.run_probe("claude", [f"{FLAG} unknown"], resolved_home=self.home)
        for name in ("settings.json", "settings.local.json"):
            config = self.project / ".claude" / name
            self.write(config, claude_enabled)
            self.run_probe("claude", [f"{FLAG} on"], resolved_home=self.home)
            config.unlink()
        self.env[FLAG] = "1"
        self.run_probe("claude", [f"{FLAG} on"], resolved_home=self.home)
        del self.env[FLAG]

        self.run_probe("codex", ["tools.update_plan.enabled unknown", *features], resolved_home=self.home)
        override = self.root / "override"
        self.write(override / "config.toml", f'unrelated = "{CANARY}"\n[tools.update_plan]\nenabled = false\n')
        self.env["CODEX_HOME"] = str(override)
        self.run_probe("codex", ["tools.update_plan.enabled off", *features], resolved_home=self.home)
        del self.env["CODEX_HOME"]

        del self.env["HOME"]
        self.run_probe("claude", [f"{FLAG} on"], resolved_home=self.home)
        self.run_probe("codex", ["tools.update_plan.enabled on", *features], resolved_home=self.home)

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

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Named pipe settings require POSIX")
    def test_claude_fifo_settings_sources(self):
        home = self.home / ".claude/settings.json"
        project = self.project / ".claude/settings.json"
        local = self.project / ".claude/settings.local.json"
        target = self.root / "settings-target"
        enabled = json.dumps({"env": {FLAG: "1"}, "unrelated": CANARY})
        for path, independent in ((home, local), (project, home), (local, home)):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                os.mkfifo(path)
                self.run_probe("claude", [f"{FLAG} unknown"], timeout=10)
                self.write(independent, enabled)
                self.run_probe("claude", [f"{FLAG} on"], timeout=10)

                path.rename(target)
                path.symlink_to(target)
                self.run_probe("claude", [f"{FLAG} on"], timeout=10)
                independent.unlink()
                self.run_probe("claude", [f"{FLAG} unknown"], timeout=10)

                target.unlink()
                self.run_probe("claude", [f"{FLAG} off"], timeout=10)
                self.write(target, enabled)
                self.run_probe("claude", [f"{FLAG} on"], timeout=10)
                path.unlink()
                target.unlink()

    def stub_codex(self, output, exit_code=0, *, directory=None, windows=False):
        directory = self.bin if directory is None else directory
        script = directory / "codex-stub.py"
        self.write(script, (
            "import json, os\n"
            "from pathlib import Path\n"
            "import sys\n"
            "args = [str(len(sys.argv) - 1), *sys.argv[1:]]\n"
            "with Path(__file__).with_name('codex.calls').open('ab') as calls:\n"
            "    calls.write(('\\n'.join(args) + '\\n').encode('utf-8'))\n"
            "lookup = {'restriction': os.environ.get('NODEFAULTCURRENTDIRECTORYINEXEPATH'),\n"
            "          'path': os.environ.get('PATH'), 'cwd': str(Path.cwd())}\n"
            "Path(__file__).with_name('codex.lookup').write_text(json.dumps(lookup), encoding='utf-8')\n"
            f"print({output!r})\n"
            f"print({CANARY!r}, file=sys.stderr)\n"
            f"sys.exit({exit_code})\n"
        ))
        if os.name == "nt":
            self.write(directory / "codex.cmd", f'@echo off\r\n"{sys.executable}" -I "{script}" %*\r\nexit /b %errorlevel%\r\n')
        else:
            stub = directory / ("codex.cmd" if windows else "codex")
            self.write(stub, f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I {shlex.quote(str(script))} "$@"\n')
            stub.chmod(0o700)

    def stub_windows_codex(self, output, exit_code=0):
        self.stub_codex(output, exit_code, windows=True)
        self.stub_codex(output, exit_code, directory=self.project, windows=True)
        self.env["PATH"] = ";".join(("", str(self.root / "missing"), str(self.bin), ""))
        self.expected_launcher_path = f"{self.root / 'missing'};{self.bin}"
        self.env["PATHEXT"] = ".exe;.cmd"

    def test_codex_resolved_shim(self):
        self.stub_windows_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"], windows=True)
        (self.bin / "codex.cmd").unlink()
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"], windows=True, codex_args=None)
        del self.env["PATH"]
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"], windows=True, codex_args=None)

    def test_codex_approved_shim_changes(self):
        for exit_code, status, returncode in ((0, "success", 0), (7, "failure", 1)):
            self.stub_windows_codex(CANARY, exit_code)
            for action, args in APPROVED_COMMANDS:
                with self.subTest(action=action, exit_code=exit_code):
                    self.run_probe(action, [status], windows=True, codex_args=args, returncode=returncode)
        (self.bin / "codex.cmd").unlink()
        for action, _ in APPROVED_COMMANDS:
            self.run_probe(action, ["failure"], windows=True, codex_args=None, returncode=1)

    def test_codex_quoted_shim_directory(self):
        for name in ("bin with spaces", "bin;archive with spaces"):
            with self.subTest(name=name):
                self.bin = self.root / name
                self.bin.mkdir()
                self.stub_windows_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
                self.env["PATH"] = ";".join(('""', f'"{self.root / "missing"}"', f'"{self.bin}"', '""'))
                directory = f'"{self.bin}"' if ";" in str(self.bin) else str(self.bin)
                self.expected_launcher_path = f"{self.root / 'missing'};{directory}"
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"], windows=True)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=True, codex_args=args)
                (self.bin / "codex.cmd").unlink()
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"], windows=True, codex_args=None)
                for action, _ in APPROVED_COMMANDS:
                    self.run_probe(action, ["failure"], windows=True, codex_args=None, returncode=1)
        self.env["PATH"] = '"' + CANARY
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"], windows=True, codex_args=None)
        for action, _ in APPROVED_COMMANDS:
            self.run_probe(action, ["failure"], windows=True, codex_args=None, returncode=1)

    def test_codex_valid_path_prefix(self):
        self.stub_windows_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        self.env["PATH"] = f'{self.bin};"{CANARY}'
        self.expected_launcher_path = str(self.bin)
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"], windows=True)
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], windows=True, codex_args=args)

    def test_codex_unresolved_windows_junction(self):
        later_bin = self.root / "later-bin"
        self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=True)
        self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", windows=True, directory=later_bin)
        self.env["PATH"] = f"{self.bin};{later_bin}"
        self.env["PATHEXT"] = ".cmd"
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                       windows=True, junction_error=self.bin, codex_args=None)
        for action, _ in APPROVED_COMMANDS:
            self.run_probe(action, ["failure"], windows=True, junction_error=self.bin, codex_args=None, returncode=1)
        self.assertFalse((later_bin / "codex.calls").exists())

        self.expected_launcher_path = str(later_bin)
        launcher = self.bin / "codex.cmd"
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                       windows=True, junction_error=self.bin, launcher=launcher)
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], windows=True, junction_error=self.bin, launcher=launcher, codex_args=args)
        self.assertFalse((later_bin / "codex.calls").exists())

        self.expected_launcher_path = str(self.bin)
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                       windows=True, junction_error=later_bin)
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], windows=True, junction_error=later_bin, codex_args=args)
        self.assertFalse((later_bin / "codex.calls").exists())

        empty_bin = self.root / "empty-bin"
        empty_bin.mkdir()
        self.env["PATH"] = f"{empty_bin};{self.bin};{later_bin}"
        self.expected_launcher_path = f"{self.bin};{later_bin}"
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                       windows=True, junction_error=empty_bin)
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], windows=True, junction_error=empty_bin, codex_args=args)
        self.assertFalse((later_bin / "codex.calls").exists())

    @unittest.skipIf(os.name == "nt", "POSIX directory search permissions require POSIX")
    def test_codex_skips_unsearchable_path_directories(self):
        blocked = self.root / "blocked"
        blocked_bin = blocked / "bin"
        for directory in (blocked, blocked_bin):
            self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", directory=directory)
        self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true")
        blocked.chmod(0o600)
        self.addCleanup(blocked.chmod, 0o700)
        if os.access(blocked, os.X_OK):
            self.skipTest("Current user can traverse directories without search permission")

        self.env["PATH"] = os.pathsep.join(map(str, (blocked, blocked_bin, self.bin)))
        self.expected_launcher_path = str(self.bin)
        for launcher in (None, self.bin / "codex"):
            self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                           launcher=launcher)
            for action, args in APPROVED_COMMANDS:
                self.run_probe(action, ["success"], codex_args=args, launcher=launcher)
        blocked.chmod(0o700)
        for directory in (blocked, blocked_bin):
            self.assertFalse((directory / "codex.calls").exists())

    def test_probe_ignores_project_pythonpath(self):
        self.write(self.project / "json.py", (
            f"print({CANARY!r})\n"
            f"raise RuntimeError({CANARY!r})\n"
        ))
        self.env["PYTHONPATH"] = "."
        self.write(self.home / ".claude/settings.json", json.dumps({"env": {FLAG: "1"}}))
        self.run_probe("claude", [f"{FLAG} on"])

        self.write(self.home / ".codex/config.toml", "[tools.update_plan]\nenabled = true\n")
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 on", "multi_agent off"])
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], codex_args=args)

    def test_codex_ignores_node_preloads(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node is unavailable for the real preload fixture")
        marker = self.project / "preload.calls"
        self.write(self.project / "preload.cjs", f'require("node:fs").writeFileSync("preload.calls", {json.dumps(CANARY)});\n')
        options = "--require=./preload.cjs"
        self.env["NODE_OPTIONS"] = options
        control = subprocess.run([node, "-e", "0"], cwd=self.project, env=self.env, capture_output=True)
        self.assertEqual(control.returncode, 0)
        self.assertEqual(marker.read_text(), CANARY)
        marker.unlink()

        script = self.bin / "codex-stub.cjs"
        self.write(script, (
            "const fs = require('node:fs');\n"
            "const path = require('node:path');\n"
            "const args = process.argv.slice(2);\n"
            "fs.writeFileSync(path.join(__dirname, 'codex.calls'), [args.length, ...args].join('\\n') + '\\n');\n"
            "fs.writeFileSync(path.join(__dirname, 'codex.lookup'), JSON.stringify({\n"
            "  restriction: process.env.NODEFAULTCURRENTDIRECTORYINEXEPATH || null,\n"
            "  path: process.env.PATH, cwd: process.cwd()\n"
            "}));\n"
            "if (process.env.NODE_OPTIONS !== undefined) process.exit(7);\n"
            "console.log('multi_agent_v2 stable false\\nmulti_agent stable true');\n"
        ))
        if os.name != "nt":
            (self.bin / "node").symlink_to(node)
        self.env["PATHEXT"] = ".cmd"
        platforms = (True,) if os.name == "nt" else (False, True)
        for windows in platforms:
            launcher = self.bin / ("codex.cmd" if windows else "codex")
            if os.name == "nt":
                self.write(launcher, f'@echo off\r\n"{node}" "{script}" %*\r\nexit /b %errorlevel%\r\n')
            elif windows:
                self.write(launcher, f'#!/bin/sh\nexec {shlex.quote(node)} {shlex.quote(str(script))} "$@"\n')
                launcher.chmod(0o700)
            else:
                self.write(launcher, '#!/usr/bin/env node\n' + script.read_text())
                launcher.chmod(0o700)
            for explicit in (None, launcher):
                with self.subTest(windows=windows, explicit=explicit):
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   windows=windows, launcher=explicit)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], windows=windows, codex_args=args, launcher=explicit)
                    self.assertFalse(marker.exists())
                    self.assertEqual(self.env["NODE_OPTIONS"], options)

    @unittest.skipIf(os.name == "nt", "POSIX symlink lookup requires POSIX")
    def test_codex_symlink_path(self):
        decoy = self.bin
        self.stub_codex(f"multi_agent_v2 stable false\nmulti_agent stable true\n{CANARY}")
        version = self.root / "versions" / "v1"
        version.mkdir(parents=True)
        (self.root / "current").symlink_to(version, target_is_directory=True)
        self.bin = version.parent / "bin"
        self.bin.mkdir()
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        self.env["PATH"] = str(self.root / "current" / ".." / "bin")
        self.env["NODEFAULTCURRENTDIRECTORYINEXEPATH"] = "unchanged"
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"])
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], codex_args=args)
        self.assertFalse((decoy / "codex.calls").exists())

    def test_codex_missing_launcher(self):
        self.write(self.home / ".codex/config.toml", "[tools.update_plan]\nenabled = true\n")
        self.run_probe("codex", ["tools.update_plan.enabled on", "multi_agent_v2 unknown", "multi_agent unknown"], codex_args=None)

    @unittest.skipIf(os.name == "nt", "POSIX default PATH lookup requires POSIX")
    def test_codex_unset_path(self):
        self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false")
        del self.env["PATH"]
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                       codex_args=None, default_path=self.bin)
        for action, _ in APPROVED_COMMANDS:
            self.run_probe(action, ["failure"], codex_args=None, returncode=1, default_path=self.bin)

    def test_codex_skips_relative_launcher_directories(self):
        relative = self.project / "relative-bin"
        platforms = (True,) if os.name == "nt" else (False, True)
        for windows in platforms:
            with self.subTest(windows=windows):
                self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=windows)
                for directory in (self.project, relative):
                    self.stub_codex(
                        "multi_agent_v2 stable true\nmulti_agent stable false",
                        directory=directory,
                        windows=windows,
                    )
                separator = ";" if windows else os.pathsep
                self.env["PATHEXT"] = ".cmd"
                self.env["PATH"] = separator.join(("", ".", "relative-bin", str(self.bin)))
                self.expected_launcher_path = str(self.bin)
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                               windows=windows)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=windows, codex_args=args)

                self.env["PATH"] = separator.join(("", ".", "relative-bin"))
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                               windows=windows, codex_args=None)
                for action, _ in APPROVED_COMMANDS:
                    self.run_probe(action, ["failure"], windows=windows, codex_args=None, returncode=1)
                self.assertFalse((relative / "codex.calls").exists())

                self.env["PATH"] = str(self.bin)
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                               windows=windows)

    def test_codex_skips_absolute_project_launcher_directories(self):
        self.project = self.home / "checkout"
        self.bin = self.home / ".local/share/mise/installs/node/24/bin"
        self.project.mkdir()
        self.bin.mkdir(parents=True)
        (self.home / ".git").mkdir()
        local_bin = self.project / ".venv" / "bin"
        subdirectory = self.project / "src"
        subdirectory.mkdir()
        self.write(self.project / ".git", "gitdir: synthetic-worktree-metadata\n")
        self.env["PATHEXT"] = ".cmd"
        platforms = (True,) if os.name == "nt" else (False, True)
        for windows in platforms:
            with self.subTest(windows=windows):
                self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=windows)
                self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", directory=local_bin, windows=windows)
                separator = ";" if windows else os.pathsep
                self.env["PATH"] = separator.join((str(local_bin), str(self.bin)))
                self.expected_launcher_path = str(self.bin)
                for cwd in (self.project, subdirectory):
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   windows=windows, cwd=cwd)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], windows=windows, cwd=cwd, codex_args=args)
                self.assertFalse((local_bin / "codex.calls").exists())

                launcher = local_bin / ("codex.cmd" if windows else "codex")
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"],
                               windows=windows, cwd=subdirectory, launcher=launcher, launcher_dir=local_bin)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=windows, cwd=subdirectory, codex_args=args,
                                   launcher=launcher, launcher_dir=local_bin)
                self.assertFalse((self.bin / "codex.calls").exists())

                relative_launcher = launcher.relative_to(self.project)
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                               windows=windows, launcher=relative_launcher, codex_args=None)
                for action, _ in APPROVED_COMMANDS:
                    self.run_probe(action, ["failure"], windows=windows, launcher=relative_launcher,
                                   codex_args=None, returncode=1)
                self.assertFalse((local_bin / "codex.calls").exists())

                self.env["PATH"] = str(local_bin)
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                               windows=windows, cwd=subdirectory, codex_args=None)
                for action, _ in APPROVED_COMMANDS:
                    self.run_probe(action, ["failure"], windows=windows, cwd=subdirectory, codex_args=None, returncode=1)
                self.assertFalse((local_bin / "codex.calls").exists())

                self.expected_launcher_path = "" if windows else os.devnull
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"],
                               windows=windows, launcher=launcher, launcher_dir=local_bin)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=windows, codex_args=args,
                                   launcher=launcher, launcher_dir=local_bin)

    def test_codex_skips_project_case_alias(self):
        alias = self.project.with_name(self.project.name.upper())
        if not alias.exists() or not alias.samefile(self.project):
            self.skipTest("Temporary directory is on a case-sensitive filesystem")
        local_bin = self.project / "bin"
        self.env["PATHEXT"] = ".cmd"
        platforms = (True,) if os.name == "nt" else (False, True)
        for windows in platforms:
            with self.subTest(windows=windows):
                self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", directory=local_bin, windows=windows)
                self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=windows)
                separator = ";" if windows else os.pathsep
                self.env["PATH"] = separator.join((str(alias / "bin"), str(self.bin)))
                self.expected_launcher_path = str(self.bin)
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"], windows=windows)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=windows, codex_args=args)
                self.assertFalse((local_bin / "codex.calls").exists())

    @unittest.skipIf(os.name == "nt", "Symlink fixture exercises POSIX and simulated Windows")
    def test_codex_skips_project_linked_child_node(self):
        marker = self.project / "node.calls"
        decoy = self.project / "node"
        decoy_script = f"#!/bin/sh\nprintf decoy > {shlex.quote(str(marker))}\nexit 7\n"
        self.write(decoy, decoy_script)
        decoy.chmod(0o700)
        external_decoy = self.root / "external-node"
        self.write(external_decoy, decoy_script)
        external_decoy.chmod(0o700)
        selector = self.project / "node-selector"
        selector.symlink_to(external_decoy)
        chain_bin = self.root / "chain-bin"
        chain_bin.mkdir()
        (chain_bin / "node").symlink_to(selector)
        (chain_bin / "node.cmd").symlink_to(selector)
        linked_bin = self.root / "linked-bin"
        linked_bin.mkdir()
        linked_exe_bin = self.root / "linked-exe-bin"
        linked_exe_bin.mkdir()
        (linked_bin / "node").symlink_to(decoy)
        (linked_bin / "node.cmd").symlink_to(decoy)
        (linked_exe_bin / "node.exe").symlink_to(decoy)
        node_bin = self.root / "node-bin"
        self.write(node_bin / "node", f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I "$@"\n')
        (node_bin / "node").chmod(0o700)
        (node_bin / "node.exe").symlink_to(node_bin / "node")
        self.env["PATHEXT"] = ".cmd"
        for windows in (False, True):
            with self.subTest(windows=windows):
                self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=windows)
                launcher = self.bin / ("codex.cmd" if windows else "codex")
                separator = ";" if windows else os.pathsep
                unsafe_bins = (chain_bin, linked_bin, linked_exe_bin)
                if not windows:
                    script = self.bin / "codex-stub.py"
                    self.write(launcher, f'#!/bin/sh\nexec node {shlex.quote(str(script))} "$@"\n')
                for explicit in (None, launcher):
                    trusted_bins = (self.bin, node_bin) if explicit is None else (node_bin,)
                    self.env["PATH"] = separator.join(map(str, (*unsafe_bins, *trusted_bins)))
                    expected_bins = trusted_bins if windows else (linked_exe_bin, *trusted_bins)
                    self.expected_launcher_path = separator.join(map(str, expected_bins))
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   windows=windows, launcher=explicit)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], windows=windows, codex_args=args, launcher=explicit)
                    self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == "nt", "Symlink fixture simulates Windows command lookup on POSIX")
    def test_codex_windows_node_precedence(self):
        marker = self.project / "node.calls"
        decoy = self.project / "node.cmd"
        self.write(decoy, f"#!/bin/sh\nprintf decoy > {shlex.quote(str(marker))}\nexit 7\n")
        decoy.chmod(0o700)
        node_bin = self.root / "node-bin"
        self.write(node_bin / "node.exe", f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I "$@"\n')
        (node_bin / "node.exe").chmod(0o700)
        (node_bin / "node.cmd").symlink_to(decoy)
        (node_bin / "node.js").symlink_to(decoy)
        (node_bin / "node.com").symlink_to(decoy)
        self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=True)
        launcher = self.bin / "codex.cmd"
        script = self.bin / "codex-stub.py"
        self.write(launcher, '@echo off\r\nset dp0=%~dp0\r\n'
                   'IF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE (\r\n'
                   '  SET "_prog=node"\r\n)\r\nset PATHEXT=%PATHEXT:;.JS;=;%\r\n'
                   '"%_prog%" "%dp0%\\codex-stub.py" %*\r\n')
        for candidate in (launcher, node_bin / "node.exe", node_bin / "node.com", node_bin / "node.cmd"):
            uppercase = candidate.with_suffix(candidate.suffix.upper())
            if not uppercase.exists():
                uppercase.symlink_to(candidate.name)
        simulator = self.bin / "codex-simulation"
        self.write(simulator, '#!/bin/sh\nset -f\nIFS=";"\n'
                   f'if [ -f {shlex.quote(str(self.bin / "node.exe"))} ]; then\n'
                   f'  exec {shlex.quote(str(self.bin / "node.exe"))} {shlex.quote(str(script))} "$@"\n'
                   'fi\n'
                   'extensions="${PATHEXT:-.exe;.com;.bat;.cmd}"\n'
                   'case "$extensions" in *";.js;"*) skip_js=1;; esac\n'
                   'for directory in $PATH; do\n'
                   '  for suffix in $extensions; do\n'
                   '    if [ "$skip_js" = 1 ] && [ "$suffix" = ".js" ]; then continue; fi\n'
                   '    interpreter="$directory/node$suffix"\n'
                   '    if [ -f "$interpreter" ] && [ -x "$interpreter" ]; then\n'
                   f'      exec "$interpreter" {shlex.quote(str(script))} "$@"\n'
                   '    fi\n'
                   '  done\n'
                   'done\nexit 7\n')
        simulator.chmod(0o700)
        self.env["PATH"] = f"{self.bin};{node_bin}"
        for explicit in (None, launcher):
            with self.subTest(explicit=explicit):
                for pathext in (None, ".exe;.cmd", ".bat;.js;.exe;.cmd"):
                    if pathext is None:
                        self.env.pop("PATHEXT", None)
                    else:
                        self.env["PATHEXT"] = pathext
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   windows=True, launcher=explicit, simulate_cmd=simulator)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], windows=True, launcher=explicit, codex_args=args, simulate_cmd=simulator)

                for pathext, unresolved in ((".cmd;.exe", None), (".exe;.cmd", node_bin / "node.exe")):
                    self.env["PATHEXT"] = pathext
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                                   windows=True, launcher=explicit, junction_error=unresolved, codex_args=None, simulate_cmd=simulator)
                    for action, _ in APPROVED_COMMANDS:
                        self.run_probe(action, ["failure"], windows=True, launcher=explicit,
                                       junction_error=unresolved, codex_args=None, returncode=1, simulate_cmd=simulator)
                self.assertFalse(marker.exists())

        (node_bin / "node.js").unlink()
        (node_bin / "node.exe").rename(node_bin / "node.js")
        (node_bin / "node.exe").symlink_to(decoy)
        self.env["PATHEXT"] = ".bat;.js;.exe;.cmd"
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                       windows=True, codex_args=None, simulate_cmd=simulator)
        for action, _ in APPROVED_COMMANDS:
            self.run_probe(action, ["failure"], windows=True, codex_args=None, returncode=1, simulate_cmd=simulator)
        self.assertFalse(marker.exists())

        early_bin = self.root / "early-bin"
        self.write(early_bin / "node.exe", f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I "$@"\n')
        (early_bin / "node.exe").chmod(0o700)
        unsafe_cmd_bin = self.root / "unsafe-cmd-bin"
        unsafe_cmd_bin.mkdir()
        (unsafe_cmd_bin / "node.cmd").symlink_to(decoy)
        trusted_cmd_bin = self.root / "trusted-cmd-bin"
        trusted_cmd_bin.mkdir()
        (trusted_cmd_bin / "node.cmd").symlink_to(early_bin / "node.exe")
        self.env["PATHEXT"] = ".cmd"
        for explicit in (None, launcher):
            with self.subTest(ineligible_earlier_node=True, explicit=explicit):
                launcher_bins = (self.bin,) if explicit is None else ()
                self.env["PATH"] = ";".join(map(str, (*launcher_bins, early_bin, unsafe_cmd_bin, trusted_cmd_bin)))
                self.expected_launcher_path = ";".join(map(str, (*launcher_bins, early_bin, trusted_cmd_bin)))
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                               windows=True, launcher=explicit, simulate_cmd=simulator)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=True, launcher=explicit, codex_args=args, simulate_cmd=simulator)
                self.assertFalse(marker.exists())

        bundled_node = self.bin / "node.exe"
        bundled_log = self.root / "bundled-node.calls"
        self.write(bundled_node, f'#!/bin/sh\nprintf "bundled\\n" >> {shlex.quote(str(bundled_log))}\n'
                   f'exec {shlex.quote(sys.executable)} -I "$@"\n')
        bundled_node.chmod(0o700)
        for explicit in (None, launcher):
            with self.subTest(bundled_node=True, explicit=explicit):
                launcher_bins = (self.bin,) if explicit is None else ()
                self.env["PATH"] = ";".join(map(str, (self.project, *launcher_bins, unsafe_cmd_bin, trusted_cmd_bin)))
                self.expected_launcher_path = ";".join(map(str, (*launcher_bins, unsafe_cmd_bin, trusted_cmd_bin)))
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                               windows=True, launcher=explicit, simulate_cmd=simulator)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=True, launcher=explicit, codex_args=args, simulate_cmd=simulator)
                self.assertEqual(bundled_log.read_text().splitlines(), ["bundled"] * 3)
                bundled_log.unlink()
                self.assertFalse(marker.exists())

        bundled_node.unlink()
        bundled_node.symlink_to(decoy)
        self.env["PATH"] = ";".join(map(str, (self.bin, unsafe_cmd_bin, trusted_cmd_bin)))
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                       windows=True, codex_args=None, simulate_cmd=simulator)
        for action, _ in APPROVED_COMMANDS:
            self.run_probe(action, ["failure"], windows=True, codex_args=None, returncode=1, simulate_cmd=simulator)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(os.name == "nt", "Native cmd.exe interpreter lookup requires Windows")
    def test_codex_native_windows_default_node_precedence(self):
        output = f"multi_agent_v2 stable false\nmulti_agent stable true\n{CANARY}"
        self.stub_codex(output)
        launcher = self.bin / "codex.cmd"
        script = self.bin / "codex-stub.py"
        marker = self.bin / "node.interpreter"
        self.write(script, (
            "from pathlib import Path\n"
            "import sys\n"
            "Path(__file__).with_name('node.interpreter').write_text(Path(sys.executable).name, encoding='utf-8')\n"
            + script.read_text(encoding="utf-8")
        ))
        self.write(launcher, '@echo off\r\nset dp0=%~dp0\r\n'
                   'IF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE (\r\n'
                   '  SET "_prog=node"\r\n)\r\nset PATHEXT=%PATHEXT:;.JS;=;%\r\n'
                   '"%_prog%" -I "%dp0%\\codex-stub.py" %*\r\nexit /b %errorlevel%\r\n')

        node_bin = self.root / "node-bin"
        node_bin.mkdir()
        python = Path(sys._base_executable)
        candidates = ("node.exe", "node.com")
        for name in candidates:
            shutil.copyfile(python, node_bin / name)
        for library in python.parent.glob("*.dll"):
            shutil.copyfile(library, node_bin / library.name)
        self.write(node_bin / "pyvenv.cfg", f"home = {python.parent}\ninclude-system-site-packages = false\n")
        self.env.pop("PATHEXT", None)
        self.env["NODEFAULTCURRENTDIRECTORYINEXEPATH"] = "1"
        for explicit in (None, launcher):
            self.env["PATH"] = f"{self.bin};{node_bin}" if explicit is None else str(node_bin)
            for action, args in (("codex", ("features", "list")), *APPROVED_COMMANDS):
                with self.subTest(explicit=explicit, action=action):
                    control = subprocess.run([str(launcher), *args], cwd=self.project, env=self.env,
                                             capture_output=True, text=True, timeout=30)
                    self.assertEqual(control.returncode, 0, control.stderr)
                    self.assertEqual(control.stdout.splitlines(), output.splitlines())
                    selected = marker.read_text(encoding="utf-8").lower()
                    self.assertIn(selected, candidates)
                    unused = next(name for name in candidates if name != selected)
                    marker.unlink()
                    (self.bin / "codex.calls").unlink()
                    (self.bin / "codex.lookup").unlink()

                    expected = ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"] if action == "codex" else ["success"]
                    for unresolved in (None, node_bin / unused):
                        self.run_probe(action, expected, launcher=explicit, codex_args=args, junction_error=unresolved)
                        self.assertEqual(marker.read_text(encoding="utf-8").lower(), selected)
                        marker.unlink()

                    blocked = ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"] if action == "codex" else ["failure"]
                    self.run_probe(action, blocked, launcher=explicit, codex_args=None, junction_error=node_bin / selected,
                                   returncode=0 if action == "codex" else 1)
                    self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == "nt", "POSIX npm interpreter lookup requires POSIX")
    def test_codex_posix_node_precedence(self):
        marker = self.project / "node.calls"
        decoy = self.project / "node-decoy"
        self.write(decoy, f"#!/bin/sh\nprintf decoy > {shlex.quote(str(marker))}\nexit 7\n")
        decoy.chmod(0o700)
        node_bin = self.root / "node-bin"
        node_stub_script = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I "$@"\n'
        self.write(node_bin / "node", node_stub_script)
        (node_bin / "node").chmod(0o700)
        (node_bin / "node.exe").symlink_to(decoy)
        self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true")
        launcher = self.bin / "codex"
        script = self.bin / "codex-stub.py"
        self.write(launcher, f'#!/bin/sh\nexec node {shlex.quote(str(script))} "$@"\n')
        self.env["PATH"] = os.pathsep.join(map(str, (self.bin, node_bin)))
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"])
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], codex_args=args)

        exe_bin = self.root / "exe-bin"
        self.write(exe_bin / "node.exe", node_stub_script)
        (exe_bin / "node.exe").chmod(0o700)
        self.write(launcher, f'#!/bin/sh\nbasedir={shlex.quote(str(self.bin))}\n'
                   'PROG_EXE="$basedir/node.exe"\n'
                   'if ! [ -x "$PROG_EXE" ]; then\n'
                   '  PROG_EXE="$basedir/node"\n'
                   '  if ! [ -x "$PROG_EXE" ]; then\n'
                   '    PROG_EXE=node\n'
                   '    if ! [ -x "$PROG_EXE" ]; then\n'
                   '      PROG_EXE=node.exe\n'
                   '    fi\n'
                   '  fi\n'
                   'fi\n'
                   f'exec "$PROG_EXE" {shlex.quote(str(script))} "$@"\n')
        self.env["PATH"] = os.pathsep.join(map(str, (self.bin, node_bin, exe_bin)))
        self.expected_launcher_path = os.pathsep.join(map(str, (self.bin, exe_bin)))
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"])
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], codex_args=args)

        (self.bin / "node.exe").symlink_to(exe_bin / "node.exe")
        (self.bin / "node").symlink_to(decoy)
        self.expected_launcher_path = self.env["PATH"]
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"])
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], codex_args=args)
        self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == "nt", "POSIX npm shell helper lookup requires POSIX")
    def test_codex_skips_project_linked_npm_shell_helpers(self):
        marker = self.project / "helper.calls"
        decoy = self.project / "helper"
        self.write(decoy, f"#!/bin/sh\nprintf decoy > {shlex.quote(str(marker))}\nexit 7\n")
        decoy.chmod(0o700)
        helpers = {
            "dirname": 'printf "%s\\n" "${1%/*}"\n',
            "sed": 'IFS= read -r value\nprintf "%s\\n" "$value"\n',
            "cygpath": 'printf "%s\\n" "$2"\n',
            "wslpath": 'printf "%s\\n" "$2"\n',
        }
        unsafe_bins = {}
        for name in (*helpers, "uname"):
            directory = self.root / (name + "-bin")
            directory.mkdir()
            (directory / name).symlink_to(decoy)
            unsafe_bins[name] = directory

        helper_bin = self.root / "helpers"
        helper_log = self.root / "helper.calls"
        for name, body in helpers.items():
            self.write(helper_bin / name, f'#!/bin/sh\nprintf "{name}\\n" >> {shlex.quote(str(helper_log))}\n' + body)
            (helper_bin / name).chmod(0o700)
        self.write(helper_bin / "node.exe", f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I "$@"\n')
        (helper_bin / "node.exe").chmod(0o700)
        self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true")
        self.env["PATH"] = os.pathsep.join(map(str, (*unsafe_bins.values(), self.bin, helper_bin)))
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"])
        self.assertFalse(marker.exists())

        launcher = self.bin / "codex"
        shim = ('#!/bin/sh\n'
                   'basedir=$(dirname "$(echo "$0" | sed -e \'s,\\\\,/,g\')")\n'
                   'basedir_win="$basedir"\n'
                   'case `uname -a` in\n'
                   '  *CYGWIN*|*MINGW*|*MSYS*)\n'
                   '    if command -v cygpath > /dev/null 2>&1; then\n'
                   '      basedir_win=`cygpath -w "$basedir"`\n'
                   '    fi\n'
                   '    ;;\n'
                   '  *WSL2*)\n'
                   '    if command -v wslpath > /dev/null 2>&1; then\n'
                   '      basedir_win=`wslpath -w "$basedir"`\n'
                   '    fi\n'
                   '    ;;\n'
                   'esac\n'
                   'PROG_EXE="$basedir/node.exe"\n'
                   'if ! [ -x "$PROG_EXE" ]; then\n'
                   '  PROG_EXE="$basedir/node"\n'
                   '  if ! [ -x "$PROG_EXE" ]; then\n'
                   '    PROG_EXE=node\n'
                   '    if ! [ -x "$PROG_EXE" ]; then PROG_EXE=node.exe; fi\n'
                   '  fi\n'
                   'fi\n'
                   'exec "$PROG_EXE" "$basedir_win/codex-stub.py" "$@"\n')
        legacy_wslpath = '`wslpath -w "$basedir"`'
        published_wslpath = '"$(wslpath -w "$basedir" 2> /dev/null)"'
        wsl_identity = ("Linux", "fixture", "5.15.153.1-microsoft-standard-WSL2", "#1 SMP", "x86_64")
        for identity, selected_helper, wslpath in (
            (("Linux", "fixture", "6.8.0", "#1 SMP", "x86_64"), None, legacy_wslpath),
            (("CYGWIN_NT-10.0", "fixture", "3.5.3", "2024-05-04", "x86_64"), "cygpath", legacy_wslpath),
            (("MSYS_NT-10.0", "fixture", "3.5.3", "2024-05-04", "x86_64"), "cygpath", legacy_wslpath),
            (("MINGW64_NT-10.0", "fixture", "3.5.3", "2024-05-04", "x86_64"), "cygpath", legacy_wslpath),
            (wsl_identity, "wslpath", legacy_wslpath),
            (wsl_identity, "wslpath", published_wslpath),
        ):
            self.write(launcher, shim.replace(legacy_wslpath, wslpath))
            self.write(helper_bin / "uname", f'#!/bin/sh\nprintf "uname\\n" >> {shlex.quote(str(helper_log))}\n'
                       f'printf "%s\\n" {shlex.quote(" ".join(identity))}\n')
            (helper_bin / "uname").chmod(0o700)
            inactive = [name for name in ("cygpath", "wslpath") if name != selected_helper]
            for name in ("cygpath", "wslpath"):
                helper = helper_bin / name
                helper.unlink()
                if name in inactive:
                    helper.symlink_to(decoy)
                else:
                    self.write(helper, f'#!/bin/sh\nprintf "{name}\\n" >> {shlex.quote(str(helper_log))}\n' + helpers[name])
                    helper.chmod(0o700)
            self.expected_launcher_path = os.pathsep.join(map(str, (*(unsafe_bins[name] for name in inactive), self.bin, helper_bin)))
            expected_helpers = ["sed", "dirname", "uname"]
            if selected_helper is not None:
                expected_helpers.append(selected_helper)
            for explicit in (None, launcher):
                with self.subTest(identity=identity, wslpath=wslpath, explicit=explicit):
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   launcher=explicit, system_identity=identity)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], codex_args=args, launcher=explicit, system_identity=identity)
                    self.assertEqual(helper_log.read_text().splitlines(), expected_helpers * 3)
                    helper_log.unlink()
                    self.assertFalse(marker.exists())

        node_bin = self.root / "node-bin"
        node_bin.mkdir()
        (helper_bin / "node.exe").rename(node_bin / "node.exe")
        for name in ("sed", "dirname", "uname", "wslpath"):
            (node_bin / name).symlink_to(decoy)
        self.env["PATH"] = os.pathsep.join(map(str, (*unsafe_bins.values(), self.bin, helper_bin, node_bin)))
        self.expected_launcher_path = os.pathsep.join(map(str, (unsafe_bins["cygpath"], self.bin, helper_bin, node_bin)))
        for explicit in (None, launcher):
            with self.subTest(shadowed_helpers=True, explicit=explicit):
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                               launcher=explicit, system_identity=wsl_identity)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], codex_args=args, launcher=explicit, system_identity=wsl_identity)
                self.assertEqual(helper_log.read_text().splitlines(), ["sed", "dirname", "uname", "wslpath"] * 3)
                helper_log.unlink()
                self.assertFalse(marker.exists())

        excluded_bin = self.root / "excluded-bin"
        excluded_bin.mkdir()
        (excluded_bin / "dirname").symlink_to(helper_bin / "dirname")
        (excluded_bin / "sed").symlink_to(decoy)
        remaining_bin = self.root / "remaining-bin"
        remaining_bin.mkdir()
        for name in ("sed", "uname", "wslpath"):
            (remaining_bin / name).symlink_to(helper_bin / name)
        self.env["PATH"] = os.pathsep.join(map(str, (self.bin, excluded_bin, remaining_bin, node_bin, helper_bin)))
        for explicit in (None, launcher):
            with self.subTest(excluded_helper=True, explicit=explicit):
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                               codex_args=None, launcher=explicit, system_identity=wsl_identity)
                for action, _ in APPROVED_COMMANDS:
                    self.run_probe(action, ["failure"], codex_args=None, returncode=1,
                                   launcher=explicit, system_identity=wsl_identity)
                self.assertFalse(marker.exists())

        first_node_bin = self.root / "first-node-bin"
        node_log = self.root / "node.calls"
        if helper_log.exists():
            helper_log.unlink()
        for name in ("node.exe", "node"):
            self.write(first_node_bin / name, f'#!/bin/sh\nprintf "{name}\\n" >> {shlex.quote(str(node_log))}\n'
                       f'exec {shlex.quote(sys.executable)} -I "$@"\n')
            (first_node_bin / name).chmod(0o700)
            (helper_bin / name).symlink_to(decoy)
        self.env["PATH"] = os.pathsep.join(map(str, (self.bin, first_node_bin, helper_bin)))
        self.expected_launcher_path = self.env["PATH"]
        for node_name in ("node.exe", "node"):
            if node_name == "node":
                (self.project / "node").symlink_to(decoy)
            for explicit in (None, launcher):
                with self.subTest(shadowed_node=node_name, explicit=explicit):
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   launcher=explicit, system_identity=wsl_identity)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], codex_args=args, launcher=explicit, system_identity=wsl_identity)
                    self.assertEqual(node_log.read_text().splitlines(), [node_name] * 3)
                    self.assertEqual(helper_log.read_text().splitlines(), ["sed", "dirname", "uname", "wslpath"] * 3)
                    node_log.unlink()
                    helper_log.unlink()
                    self.assertFalse(marker.exists())

        (excluded_bin / "node").symlink_to(first_node_bin / "node")
        self.env["PATH"] = os.pathsep.join(map(str, (self.bin, excluded_bin, helper_bin)))
        for explicit in (None, launcher):
            with self.subTest(excluded_node=True, explicit=explicit):
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 unknown", "multi_agent unknown"],
                               codex_args=None, launcher=explicit, system_identity=wsl_identity)
                for action, _ in APPROVED_COMMANDS:
                    self.run_probe(action, ["failure"], codex_args=None, returncode=1,
                                   launcher=explicit, system_identity=wsl_identity)
                self.assertFalse(node_log.exists())
                self.assertFalse(marker.exists())

        if helper_log.exists():
            helper_log.unlink()
        for node_name in ("node.exe", "node"):
            sibling = self.bin / node_name
            sibling.symlink_to(first_node_bin / node_name)
            for explicit in (None, launcher):
                with self.subTest(bundled_node=node_name, explicit=explicit):
                    launcher_bins = (self.bin,) if explicit is None else ()
                    self.env["PATH"] = os.pathsep.join(map(str, (*launcher_bins, helper_bin)))
                    self.expected_launcher_path = self.env["PATH"]
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"],
                                   launcher=explicit, system_identity=wsl_identity)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], codex_args=args, launcher=explicit, system_identity=wsl_identity)
                    self.assertEqual(node_log.read_text().splitlines(), [node_name] * 3)
                    self.assertEqual(helper_log.read_text().splitlines(), ["sed", "dirname", "uname", "wslpath"] * 3)
                    node_log.unlink()
                    helper_log.unlink()
                    self.assertFalse(marker.exists())
            sibling.unlink()

    @unittest.skipIf(os.name == "nt", "Symlink fixture exercises POSIX and simulated Windows")
    def test_codex_preserves_independent_launcher_with_linked_node(self):
        marker = self.project / "node.calls"
        decoy = self.project / "node"
        self.write(decoy, f"#!/bin/sh\nprintf decoy > {shlex.quote(str(marker))}\nexit 7\n")
        decoy.chmod(0o700)
        (self.bin / "node").symlink_to(decoy)
        (self.bin / "node.exe").symlink_to(decoy)
        later_bin = self.root / "later-bin"
        self.env["PATHEXT"] = ".cmd"
        for windows in (False, True):
            with self.subTest(windows=windows):
                self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true", windows=windows)
                self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", windows=windows, directory=later_bin)
                separator = ";" if windows else os.pathsep
                self.env["PATH"] = separator.join((str(self.bin), str(later_bin)))
                self.expected_launcher_path = str(later_bin)
                self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"], windows=windows)
                for action, args in APPROVED_COMMANDS:
                    self.run_probe(action, ["success"], windows=windows, codex_args=args)
                self.assertFalse((later_bin / "codex.calls").exists())

                for node_reference in ((r"%dp0%\node.exe", r"%~dp0\node.exe") if windows else ("$basedir/node", "$basedir/node.exe")):
                    if windows:
                        self.write(self.bin / "codex.cmd", '@echo off\r\nset dp0=%~dp0\r\n'
                                   f'IF EXIST "{node_reference}" (\r\n  "{node_reference}" %*\r\n)\r\n')
                    else:
                        self.write(self.bin / "codex", f'#!/bin/sh\nbasedir={shlex.quote(str(self.bin))}\n'
                                   f'if [ -x "{node_reference}" ]; then\n  exec "{node_reference}" "$@"\nfi\n')
                    self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 on", "multi_agent off"],
                                   windows=windows, launcher_dir=later_bin)
                    for action, args in APPROVED_COMMANDS:
                        self.run_probe(action, ["success"], windows=windows, codex_args=args, launcher_dir=later_bin)
                    self.assertFalse((self.bin / "codex.calls").exists())
                    self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == "nt", "POSIX symlink lookup requires POSIX")
    def test_codex_skips_project_symlink_launchers(self):
        local_bin = self.project / "bin"
        outside_bin = self.root / "other-bin"
        self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", directory=local_bin)
        self.stub_codex("multi_agent_v2 stable true\nmulti_agent stable false", directory=outside_bin)
        self.stub_codex("multi_agent_v2 stable false\nmulti_agent stable true")
        outside_link = self.root / "project-link"
        outside_link.symlink_to(local_bin, target_is_directory=True)
        inside_link = self.project / "outside-link"
        inside_link.symlink_to(outside_bin, target_is_directory=True)
        directory_chain = self.root / "directory-chain"
        directory_chain.symlink_to(Path("project") / "outside-link", target_is_directory=True)
        launcher_link = self.root / "launcher-link"
        launcher_link.mkdir()
        (launcher_link / "codex").symlink_to(local_bin / "codex")
        selector = self.project / "codex-selector"
        selector.symlink_to(outside_bin / "codex")
        launcher_chain = self.root / "launcher-chain"
        launcher_chain.mkdir()
        (launcher_chain / "codex").symlink_to(selector)
        self.env["PATH"] = os.pathsep.join(map(str, (local_bin, outside_link, inside_link, directory_chain,
                                                    launcher_link, launcher_chain, self.bin)))
        self.expected_launcher_path = os.pathsep.join(map(str, (launcher_link, launcher_chain, self.bin)))
        self.run_probe("codex", ["tools.update_plan.enabled off", "multi_agent_v2 off", "multi_agent on"])
        for action, args in APPROVED_COMMANDS:
            self.run_probe(action, ["success"], codex_args=args)
        for directory in (local_bin, outside_bin):
            self.assertFalse((directory / "codex.calls").exists())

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

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Named pipe settings require POSIX")
    def test_codex_fifo_config_sources(self):
        self.stub_codex(f"multi_agent_v2 stable true\nmulti_agent stable false\n{CANARY}")
        default_home = self.home / ".codex"
        target = self.root / "config-target"
        enabled = f'unrelated = "{CANARY}"\n[tools.update_plan]\nenabled = true\n'
        features = ["multi_agent_v2 on", "multi_agent off"]
        for config_home in (default_home, self.root / "override"):
            with self.subTest(config_home=config_home):
                if config_home != default_home:
                    self.write(default_home / "config.toml", enabled)
                    self.env["CODEX_HOME"] = str(config_home)
                config = config_home / "config.toml"
                config.parent.mkdir(parents=True, exist_ok=True)
                os.mkfifo(config)
                self.run_probe("codex", ["tools.update_plan.enabled unknown", *features], timeout=10)

                config.rename(target)
                config.symlink_to(target)
                self.run_probe("codex", ["tools.update_plan.enabled unknown", *features], timeout=10)

                target.unlink()
                self.run_probe("codex", ["tools.update_plan.enabled off", *features], timeout=10)
                self.write(target, enabled)
                self.run_probe("codex", ["tools.update_plan.enabled on", *features], timeout=10)
                config.unlink()
                target.unlink()


if __name__ == "__main__":
    unittest.main()
