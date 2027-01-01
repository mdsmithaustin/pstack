import argparse
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POTETO = "tests/skills/poteto-mode/scripts"
RECAP = "tests/skills/pr-recap"


class SkillPackages(unittest.TestCase):
    def test_runtime_manifests(self):
        """D-1: And you are correct skill directories should only include scripts the skill uses at run time."""
        for directory in ("skills/poteto-mode/scripts", "skills/pr-recap/scripts/sketch"):
            with self.subTest(directory=directory):
                package = json.loads((ROOT / directory / "package.json").read_text())
                self.assertFalse(package.get("devDependencies"))
                self.assertTrue({"test", "typecheck"}.isdisjoint(package.get("scripts", {})))
                self.assertTrue((ROOT / directory / "bun.lock").is_file())

    def test_developer_commands(self):
        """D-2: Tools and other scrips should be in tools or other places that are not installed with npx skills"""
        install = ("bun", "install", "--frozen-lockfile")
        test = ("bun", "run", "test")
        prerequisites = {
            POTETO: ("skills/poteto-mode/scripts", POTETO),
            RECAP: ("skills/pr-recap/scripts/sketch",),
        }
        checks = [(POTETO, test), (POTETO, ("bun", "run", "typecheck")), (RECAP, test)]
        expected = checks + [(path, install) for paths in prerequisites.values() for path in paths]
        directories = {directory for directory, _ in expected}

        def assert_commands(commands):
            self.assertCountEqual(commands, expected)
            for check in checks:
                for path in prerequisites[check[0]]:
                    self.assertLess(commands.index((path, install)), commands.index(check), (path, check))

        workflow = json.loads(subprocess.check_output(
            ["bun", "-e", "console.log(JSON.stringify(Bun.YAML.parse(await Bun.stdin.text())))"],
            input=(ROOT / ".github/workflows/lint.yml").read_bytes(),
        ))
        job = workflow["jobs"]["skills-bun"]
        self.assertIn("pull_request", workflow["on"])
        self.assertIn("skills-bun", workflow["jobs"]["skills"]["needs"])
        steps = [step for step in job["steps"] if step.get("working-directory") in directories]
        for item in [job, *steps]:
            self.assertNotIn("if", item)
            self.assertFalse(item.get("continue-on-error"))
        assert_commands([(step["working-directory"], tuple(shlex.split(step["run"], comments=True)))
                         for step in steps])

        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp).resolve()
            for name, body in {"bash": "exit 0", "git": "pwd -P", "bun": 'echo "$PWD $*" >> "$LOG"'}.items():
                stub = bindir / name
                stub.write_text("#!/bin/sh\n" + body + "\n")
                stub.chmod(0o755)
            for name in ("mktemp", "rm", "chmod"):
                (bindir / name).symlink_to(shutil.which(name))
            log = bindir / "calls"
            subprocess.run([shutil.which("bash"), "tools/gate-check.sh", "test"], cwd=ROOT,
                           env=dict(os.environ, PATH=str(bindir), PSTACK_GATE_PYTHON="true", LOG=str(log)),
                           check=True, stdout=subprocess.PIPE)
            calls = [line.removeprefix(f"{ROOT}/").split() for line in log.read_text().splitlines()]
            assert_commands([(directory, ("bun", *args)) for directory, *args in calls
                             if directory in directories])

    def test_bun_suite_selection(self):
        for directory, pattern in ((POTETO, "*.test.ts"), (RECAP, "*.test.mjs")):
            with self.subTest(directory=directory), tempfile.TemporaryDirectory() as tmp:
                package = ROOT / directory
                shutil.copy(package / "package.json", tmp)
                suites = [path.relative_to(package) for path in package.rglob(pattern)
                          if "node_modules" not in path.parts]
                self.assertTrue(suites)
                for suite in suites:
                    probe = Path(tmp) / suite
                    probe.parent.mkdir(parents=True, exist_ok=True)
                    probe.write_text(
                        'import { test } from "bun:test"; import { appendFileSync } from "node:fs";'
                        r'test("selected", () => appendFileSync("selected", import.meta.path + "\n"));'
                    )
                subprocess.run(["bun", "run", "test"], cwd=tmp, check=True, capture_output=True)
                selected = (Path(tmp) / "selected").read_text().splitlines()
                self.assertCountEqual(selected, [str((Path(tmp) / suite).resolve()) for suite in suites])

    def test_strict_watcher_projects(self):
        package = ROOT / POTETO
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(package / "package.json", tmp)
            compiler = Path(tmp) / "tsc"
            compiler.write_text('#!/bin/sh\necho "$@" >> calls\n')
            compiler.chmod(0o755)
            subprocess.run(["bun", "run", "typecheck"], cwd=tmp, check=True, capture_output=True,
                           env=dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"]))
            calls = (Path(tmp) / "calls").read_text().splitlines()

        parser = argparse.ArgumentParser()
        parser.add_argument("--project", "-p", required=True)
        for option in ("strict", "noEmit"):
            parser.add_argument(f"--{option}", nargs="?", const="true", choices=["true", "false"])
        projects = []
        for call in calls:
            args = vars(parser.parse_args(shlex.split(call)))
            config = package / args["project"]
            model = json.loads(config.read_text())
            for option in ("strict", "noEmit"):
                enabled = model["compilerOptions"].get(option) if args[option] is None else args[option] == "true"
                self.assertIs(enabled, True)
            files = {path.resolve() for pattern in model["include"] for path in config.parent.glob(pattern)}
            for pattern in model.get("exclude", []):
                files.difference_update(path.resolve() for path in config.parent.glob(pattern))
            projects.append(files)
        for root in (ROOT / "skills/poteto-mode/scripts", package):
            expected = set((root / "watch-pr").glob("*.ts"))
            self.assertTrue(expected)
            self.assertIn(expected, projects)
