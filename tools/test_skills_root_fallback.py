"""Shipped commands that name PSTACK_SKILLS_ROOT still run when it is unset, by falling back to the owning skill's base directory."""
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
FALLBACK = re.compile(r"\$\{\{?PSTACK_SKILLS_ROOT:-(<[^>]+>/\.\.)\}\}?(/[^\"\s`\\]*)")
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
    """Install every skill as its own symlink, except owner, whose link points into a directory without its siblings."""
    root = tmp / "installed skills"
    root.mkdir(parents=True)
    for skill in SKILLS.iterdir():
        if skill.is_dir() and skill.name != owner:
            (root / skill.name).symlink_to(skill, target_is_directory=True)
    payload = tmp / "payload dir" / owner
    shutil.copytree(SKILLS / owner, payload, ignore=shutil.ignore_patterns("node_modules"))
    (root / owner).symlink_to(payload, target_is_directory=True)
    return root


def fill(word, root, owner):
    """The default as an agent fills it from the logical path the harness gives for the owning skill."""
    return word.replace(f"<{owner} base directory>", str(root / owner))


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
                done = expand(f"{SKILLS / owner}/..", tail)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(Path(done.stdout).is_file(), done.stdout)

    def test_each_fallback_reaches_the_installed_sibling_when_its_skill_is_linked_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = {}
            for path, owner, word, tail in fallbacks():
                if "{" in tail:
                    continue
                if owner not in roots:
                    roots[owner] = lone_link_install(Path(tmp) / owner, owner)
                default = fill(word, roots[owner], owner)
                for shell in SHELLS:
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), tail=tail, shell=shell[0]):
                        done = subprocess.run(shell + [f'cat -- "${{PSTACK_SKILLS_ROOT:-{default}}}{tail}"'],
                                              capture_output=True, text=True, cwd=tmp, env=env())
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertEqual(done.stdout, (SKILLS / tail.lstrip("/")).read_text(encoding="utf-8"))

    def test_the_preserve_gate_runs_when_poteto_mode_is_linked_alone(self):
        gate = next(gate["run"] for gate in json.loads((SKILLS / "poteto-mode/routes.json").read_text(encoding="utf-8"))["gates"]
                    if gate["id"] == "preserve")
        word = FALLBACK.search(gate).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            root = lone_link_install(Path(tmp), "poteto-mode")
            command = (gate.replace(word, fill(word, root, "poteto-mode"))
                       .replace("--since <start commit>", "--help").replace("python3", f'"{sys.executable}"', 1))
            for shell in SHELLS:
                with self.subTest(shell=shell[0]):
                    done = subprocess.run(shell + [command], capture_output=True, text=True, cwd=tmp, env=env())
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn("usage: preserve.py", done.stdout)

    def test_the_persona_brief_runs_from_another_directory_with_the_root_unset(self):
        doc = (SKILLS / "pstack-harness/references/named-roles.md").read_text(encoding="utf-8")
        command = next(line for line in re.findall(r"```sh\n(.*?)\n```", doc, re.DOTALL) if "subagents.py\" brief" in line)
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "installed skills"
            installed.symlink_to(SKILLS, target_is_directory=True)
            elsewhere = Path(tmp) / "elsewhere"
            elsewhere.mkdir()
            filled = command.replace("<pstack-harness base directory>", str(installed / "pstack-harness"))
            required = filled.replace("${PSTACK_SKILLS_ROOT:-" + str(installed / "pstack-harness") + "/..}", "${PSTACK_SKILLS_ROOT:?}")
            done = subprocess.run(["/bin/sh", "-c", filled], capture_output=True, text=True, cwd=elsewhere, env=env())
            old = subprocess.run(["/bin/sh", "-c", required], capture_output=True, text=True, cwd=elsewhere, env=env())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Comment Sicko", done.stdout)
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("PSTACK_SKILLS_ROOT", old.stderr)


if __name__ == "__main__":
    unittest.main()
