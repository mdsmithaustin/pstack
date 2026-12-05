import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
FALLBACK = re.compile(r"\$\{\{?PSTACK_SKILLS_ROOT:-([^}]+)\}\}?(/[^\"\s`\\]*)")
ROOT_PATH = re.compile(r"\$\{PSTACK_SKILLS_ROOT[^}]*\}/[^\"\s`)]+")
PLACEHOLDER_PATH = re.compile(r"\"(<[^<>\"]*directory>(?:/\.\.)?)(/[^\"\s`\\]+)\"")
SHIPPED = {".md", ".json", ".py", ".ts", ".sh"}
SHELLS = [argv for argv in (["bash", "--norc", "-c"], ["/bin/sh", "-c"], ["zsh", "-f", "-c"], ["dash", "-c"])
          if shutil.which(argv[0])]


def shipped_files():
    return [path for path in sorted(SKILLS.rglob("*"))
            if path.is_file() and path.suffix in SHIPPED and "node_modules" not in path.parts]


def fallbacks():
    """Each fallback as (file, owning skill, default word, path after the root)."""
    found = []
    for path in shipped_files():
        owner = path.relative_to(SKILLS).parts[0]
        found += [(path, owner, *match) for match in FALLBACK.findall(path.read_text(encoding="utf-8"))]
    return found


def lone_link_install(tmp, owner):
    root = tmp / "installed skills"
    root.mkdir(parents=True)
    for skill in SKILLS.iterdir():
        if skill.is_dir() and skill.name != owner:
            (root / skill.name).symlink_to(skill, target_is_directory=True)
    payload = tmp / "payload dir" / owner
    shutil.copytree(SKILLS / owner, payload, ignore=shutil.ignore_patterns("node_modules"))
    (root / owner).symlink_to(payload, target_is_directory=True)
    return root


def fill_logically(text, root, path):
    owner = path.relative_to(SKILLS).parts[0]
    for placeholder, value in ((f"<{owner} parent directory>", root), ("<this skill's parent directory>", root),
                               (f"<{owner} base directory>", root / owner), ("<this skill's base directory>", root / owner),
                               ("<this file's directory>", root / path.relative_to(SKILLS).parent)):
        text = text.replace(placeholder, str(value))
    return text


def placeholder_paths():
    """Each quoted command path that starts at a skill directory placeholder, as (file, owning skill, placeholder, path after it)."""
    return [(path, path.relative_to(SKILLS).parts[0], *match) for path in shipped_files()
            for match in PLACEHOLDER_PATH.findall(path.read_text(encoding="utf-8"))]


def env(**values):
    return {name: value for name, value in os.environ.items() if not name.startswith("PSTACK_")} | values


def expand(word, tail, **values):
    """What /bin/sh makes of the fallback as written, before an agent fills the placeholder."""
    return subprocess.run(["/bin/sh", "-c", f'printf %s "${{PSTACK_SKILLS_ROOT:-{word}}}{tail}"'],
                          capture_output=True, text=True, env=env(**values))


class SkillsRootFallback(unittest.TestCase):
    def test_each_fallback_runs_as_written_when_the_root_is_set(self):
        for path, _, word, tail in fallbacks():
            with self.subTest(file=path.relative_to(ROOT).as_posix(), tail=tail):
                done = expand(word, tail, PSTACK_SKILLS_ROOT="/installed")
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertEqual(done.stdout, "/installed" + tail)

    def test_each_filled_fallback_names_a_file_with_the_root_unset(self):
        for path, owner, _, tail in fallbacks():
            if "{" in tail:
                continue
            with self.subTest(file=path.relative_to(ROOT).as_posix(), tail=tail):
                done = expand(str(SKILLS), tail)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(Path(done.stdout).is_file(), done.stdout)

    def test_each_skill_path_reaches_the_installed_file_when_its_skill_is_linked_alone(self):
        commands = [(path, owner, "${PSTACK_SKILLS_ROOT:-%s}", word, tail) for path, owner, word, tail in fallbacks() if "{" not in tail]
        commands += [(path, owner, "%s", word, tail) for path, owner, word, tail in placeholder_paths()]
        with tempfile.TemporaryDirectory() as tmp:
            roots = {}
            for path, owner, form, word, tail in commands:
                if owner not in roots:
                    roots[owner] = lone_link_install(Path(tmp) / owner, owner)
                filled = fill_logically(word, roots[owner], path)
                expected = SKILLS / Path(os.path.normpath(filled + tail)).relative_to(roots[owner])
                for shell in SHELLS:
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), word=word, tail=tail, shell=shell[0]):
                        done = subprocess.run(shell + [f'cat -- "{form % filled}{tail}"'], capture_output=True, text=True, cwd=tmp, env=env())
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertEqual(done.stdout, expected.read_text(encoding="utf-8"))

    def test_the_preserve_gate_runs_when_poteto_mode_is_linked_alone(self):
        gate = next(gate["run"] for gate in json.loads((SKILLS / "poteto-mode/routes.json").read_text(encoding="utf-8"))["gates"]
                    if gate["id"] == "preserve")
        with tempfile.TemporaryDirectory() as tmp:
            root = lone_link_install(Path(tmp), "poteto-mode")
            command = (fill_logically(gate, root, SKILLS / "poteto-mode/routes.json")
                       .replace("--since <start commit>", "--help").replace("python3", f'"{sys.executable}"', 1))
            for shell in SHELLS:
                with self.subTest(shell=shell[0]):
                    done = subprocess.run(shell + [command], capture_output=True, text=True, cwd=tmp, env=env())
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn("usage: preserve.py", done.stdout)

    def test_each_root_path_the_plan_prints_reaches_the_installed_file_when_poteto_mode_is_linked_alone(self):
        facts = [part for name in ("consequence", "reach", "uncertainty", "complexity", "reversibility")
                 for part in (f"--{name}", f"low:checked the {name} in git log")]
        plans = {"routed": ["bug-fix", *facts], "fixed": ["autopilot-stack"], "full read": ["opening-a-pr"],
                 "one step": ["bug-fix", "--step", "1", "--route", "standard"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = lone_link_install(Path(tmp), "poteto-mode")
            for kind, args in plans.items():
                for harness in ("claude-code", "codex"):
                    printed = subprocess.run([sys.executable, str(SKILLS / "poteto-mode/scripts/plan.py"), *args, "--harness", harness],
                                             capture_output=True, text=True, cwd=tmp, env=env())
                    self.assertEqual(printed.returncode, 0, printed.stderr)
                    paths = [path for path in ROOT_PATH.findall(printed.stdout) if "<name>" not in path]
                    self.assertIn("/poteto-mode/playbooks/", " ".join(paths))
                    for path in paths:
                        filled = fill_logically(path, root, SKILLS / "poteto-mode/scripts/plan.py")
                        for shell in SHELLS:
                            with self.subTest(plan=kind, harness=harness, path=path, shell=shell[0]):
                                done = subprocess.run(shell + [f'cat -- "{filled}"'], capture_output=True, text=True, cwd=tmp, env=env())
                                self.assertEqual(done.returncode, 0, done.stderr)
                                self.assertEqual(done.stdout, (SKILLS / path.split("}/", 1)[1]).read_text(encoding="utf-8"))

    def test_the_persona_brief_runs_from_another_directory_with_the_root_unset(self):
        doc = (SKILLS / "pstack-harness/references/named-roles.md").read_text(encoding="utf-8")
        command = next(line for line in re.findall(r"```sh\n(.*?)\n```", doc, re.DOTALL) if "subagents.py\" brief" in line)
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "installed skills"
            installed.symlink_to(SKILLS, target_is_directory=True)
            elsewhere = Path(tmp) / "elsewhere"
            elsewhere.mkdir()
            filled = fill_logically(command, installed, SKILLS / "pstack-harness/references/named-roles.md")
            required = filled.replace("${PSTACK_SKILLS_ROOT:-" + str(installed) + "}", "${PSTACK_SKILLS_ROOT:?}")
            done = subprocess.run(["/bin/sh", "-c", filled], capture_output=True, text=True, cwd=elsewhere, env=env())
            old = subprocess.run(["/bin/sh", "-c", required], capture_output=True, text=True, cwd=elsewhere, env=env())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Comment Sicko", done.stdout)
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("PSTACK_SKILLS_ROOT", old.stderr)

    def test_the_spawn_recipe_requires_the_logical_parent_when_pstack_harness_is_linked_alone(self):
        recipe = (SKILLS / "pstack-harness/SKILL.md").read_text(encoding="utf-8").split("## Spawn a role", 1)[1].split("\n## ", 1)[0]
        commands = [command.replace("<claude-code|codex|grok|hermes> <role>", "claude-code default").replace("<persona>", "poteto-agent")
                    for command in re.findall(r'python3 "\$\{PSTACK_SKILLS_ROOT:-<pstack-harness parent directory>\}[^\n`]*', recipe)]
        self.assertEqual(len(commands), 2, commands)
        with tempfile.TemporaryDirectory() as tmp:
            root = lone_link_install(Path(tmp), "pstack-harness")
            physical_parent = (root / "pstack-harness").resolve().parent
            home = Path(tmp) / "home"
            home.mkdir()
            for command in commands:
                command = command.replace("python3", f'"{sys.executable}"', 1)
                logical = command.replace("<pstack-harness parent directory>", str(root))
                physical = command.replace("<pstack-harness parent directory>", str(physical_parent))
                for shell in SHELLS:
                    with self.subTest(command=command.split("/scripts/", 1)[1], shell=shell[0], parent="logical"):
                        done = subprocess.run(shell + [logical], capture_output=True, text=True, cwd=tmp, env=env(HOME=str(home)))
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertIn('"default"' if "check-models-config" in command else str(root), done.stdout)
                    with self.subTest(command=command.split("/scripts/", 1)[1], shell=shell[0], parent="physical"):
                        done = subprocess.run(shell + [physical], capture_output=True, text=True, cwd=tmp, env=env(HOME=str(home)))
                        self.assertNotEqual(done.returncode, 0, done.stdout)


if __name__ == "__main__":
    unittest.main()
