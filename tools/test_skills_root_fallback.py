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
PLACEHOLDER_PATH = re.compile(r"\"(<[^<>\"]*(?:directory|installed skills root)>(?:/\.\.)?)(/[^\"\s`\\]+)\"")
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
    for placeholder, value in (("<installed skills root>", root), (f"<{owner} parent directory>", root), ("<this skill's parent directory>", root),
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

    def test_persona_brief_from_another_directory_uses_the_logical_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = lone_link_install(Path(tmp), "poteto-mode")
            script = root / "poteto-mode/scripts/subagents.py"
            for shell in SHELLS:
                with self.subTest(shell=shell[0]):
                    done = subprocess.run(shell + [f'"{sys.executable}" "{script}" brief "Comment Sicko"'],
                                          capture_output=True, text=True, cwd=tmp, env=env())
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn("# Comment Sicko", done.stdout)
                    self.assertIn(str(root / "how/SKILL.md"), done.stdout)
                    physical = subprocess.run(shell + [f'"{sys.executable}" "{script.resolve()}" brief "Comment Sicko"'],
                                              capture_output=True, text=True, cwd=tmp, env=env())
                    self.assertNotEqual(physical.returncode, 0)
                    self.assertIn("missing sibling skill", physical.stderr)


if __name__ == "__main__":
    unittest.main()
