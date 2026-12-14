#!/usr/bin/env python3
"""Fail on unexempted skill sigils, legacy sibling-skill loads, or undefined skill names in model-facing text.

The scan covers tracked markdown under skills/ that is still present on disk, so deleted
files, an installed node_modules, or another untracked file never fail it. Root agents/*.md
is out of scope because PORTING.md keeps it as upstream text, including Comment Sicko's
/why and poteto-agent's /poteto-mode.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]

USER_FACING_SKILLS = frozenset({"poteto-help"})
USER_FACING = {
    "skills/create-formal-verification-skill/SKILL.md": ["Point the user at `/maintain-formal-verification-skill`"],
    "skills/create-verification-skill/SKILL.md": ["Point the user at `/maintain-verification-skill`"],
    "skills/deslop/SKILL.md": ["Use it on `/deslop`,"],
    "skills/maintain-formal-verification-skill/SKILL.md": ["point at `/create-formal-verification-skill`"],
    "skills/maintain-verification-skill/SKILL.md": ["point at `/create-verification-skill`"],
}


class Sigil(NamedTuple):
    file: str
    line: int
    spelling: str
    text: str
    in_description: bool


def skill_names(root: Path) -> list[str]:
    return sorted(p.parent.name for p in (root / "skills").glob("*/SKILL.md"))


def model_facing_files(root: Path) -> list[Path]:
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", "skills/*.md"],
                             check=True, capture_output=True, text=True).stdout
    return sorted(root / rel for rel in tracked.split("\0") if rel and (root / rel).is_file())


def sigil_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w./}}-])[/$]{re.escape(name)}(?![\w/-])")


def description_lines(lines: list[str]) -> set[int]:
    """Line numbers of the frontmatter `description:` value, including a folded continuation."""
    if not lines or lines[0].strip() != "---":
        return set()
    found: set[int] = set()
    inside = False
    for number, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            break
        if line.startswith("description:"):
            inside = True
        elif inside and not line.startswith((" ", "\t")):
            inside = False
        if inside:
            found.add(number)
    return found


def sigils(root: Path = ROOT) -> list[Sigil]:
    compiled = {name: sigil_pattern(name) for name in skill_names(root)}
    hits = []
    for path in model_facing_files(root):
        rel = path.relative_to(root).as_posix()
        lines = path.read_text(encoding="utf-8").splitlines()
        described = description_lines(lines)
        for number, line in enumerate(lines, 1):
            for pattern in compiled.values():
                hits += [Sigil(rel, number, match.group(0), line, number in described)
                         for match in pattern.finditer(line)]
    return hits


def exempt(hit: Sigil) -> bool:
    skill = hit.file.split("/")[1]
    if skill in USER_FACING_SKILLS:
        return True
    if hit.file == f"skills/{skill}/SKILL.md" and hit.spelling == f"/{skill}" and hit.in_description:
        return True
    return any(hit.spelling in passage and passage in hit.text for passage in USER_FACING.get(hit.file, ()))


def violations(root: Path = ROOT) -> list[str]:
    return [f"{hit.file}:{hit.line}: {hit.spelling}" for hit in sigils(root) if hit.spelling.startswith("/") and not exempt(hit)]


def stale_exemptions(root: Path = ROOT) -> list[str]:
    hits = sigils(root)
    stale = [f"{rel}: {passage}" for rel, passages in USER_FACING.items() for passage in passages
             if not any(hit.file == rel and hit.spelling in passage and passage in hit.text for hit in hits)]
    return stale + [f"{rel}: {passage}" for rel, passages in NOT_LOADS.items() for passage in passages
                    if not (root / rel).is_file() or passage not in (root / rel).read_text(encoding="utf-8")]


LEGACY_LOADS = (
    re.compile(r"(?:\b(?:[Uu]se|[Rr]un|[Ff]ollow|[Rr]ead|[Ss]ee|[Aa]pply|[Tt]hrough|[Rr]outes?\s+to)|→)\s+the\s+\*\*([a-z0-9][a-z0-9-]*)\*\*(?:\s+and\s+\*\*[a-z0-9-]+\*\*)?(?:\s+principle)?\s+skill"),
    re.compile(r"\b[Ww]ith\s+the\s+\*\*([a-z0-9][a-z0-9-]*)\*\*(?:\s+principle)?\s+skill"),
    re.compile(r"\b(?:(?:Phase|[Ss]tep)\s+\S+|\S+\s+section)\s+of\s+the\s+\*\*([a-z0-9][a-z0-9-]*)\*\*(?:\s+principle)?\s+skill"),
    re.compile(r"\b(?:[Pp]er|[Vv]ia)\s+(?:the\s+)?\*\*([a-z0-9][a-z0-9-]*)\*\*"),
    re.compile(r"\(the\s+\*\*([a-z0-9][a-z0-9-]*)\*\*(?:\s+principle)?\s+skills?\)"),
    re.compile(r"\b[Pp]er\s+the\s+[^.\n]{1,60}?\s+of\s+the\s+\*\*([a-z0-9][a-z0-9-]*)\*\*\s+skill"),
    re.compile(r"\b[Rr]un\s+`([a-z0-9][a-z0-9-]*)`"),
    re.compile(r"(?<!\*\* )\(\*\*(principle-[a-z0-9-]+)\*\*(?:,\s+\*\*principle-[a-z0-9-]+\*\*)*\)"),
)
SKILL_TOOL_NAME = re.compile(r"\bSkill tool with `([a-z0-9][a-z0-9-]*)`")
BOLD_SKILL = re.compile(r"\*\*([a-z0-9][a-z0-9-]*)\*\*(?=(?:\s+[a-z-]+){0,2}\s+skill\b)")
BOLD_PRINCIPLE_SHORTHAND = re.compile(r"\*\*([a-z0-9]+(?:-[a-z0-9]+)+)\*\*")


NOT_LOADS = {}


def not_a_load(text: str, rel: str, start: int, end: int) -> bool:
    for passage in NOT_LOADS.get(rel, ()):
        at = text.find(passage)
        while at != -1:
            if at <= start and end <= at + len(passage):
                return True
            at = text.find(passage, at + 1)
    return False


def legacy_loads(root: Path = ROOT) -> list[str]:
    names = set(skill_names(root))
    rows = []
    for path in model_facing_files(root):
        text = path.read_text(encoding="utf-8")
        seen = set()
        for pattern in LEGACY_LOADS:
            for match in pattern.finditer(text):
                start = text.rfind("\n", 0, match.start()) + 1
                rel = path.relative_to(root).as_posix()
                if (match.group(1) in names and match.start(1) not in seen and not text.startswith("#", start)
                        and not not_a_load(text, rel, match.start(), match.end())):
                    seen.add(match.start(1))
                    number = text.count("\n", 0, match.start()) + 1
                    rows.append(f"{rel}:{number}: {' '.join(match.group(0).split())}")
    return sorted(rows, key=lambda row: (row.split(":")[0], int(row.split(":")[1])))


def unresolved_names(root: Path = ROOT) -> list[str]:
    names = set(skill_names(root))
    rows = []
    for path in model_facing_files(root):
        rel = path.relative_to(root).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            named = set(BOLD_SKILL.findall(line))
            named |= {name for name in BOLD_PRINCIPLE_SHORTHAND.findall(line) if f"principle-{name}" in names}
            if rel == "skills/poteto-help/SKILL.md":
                named.discard("pstack-harness")
            rows += [f"{rel}:{number}: **{name}**" for name in sorted(named - names)]
            rows += [f"{rel}:{number}: `{name}`" for name in sorted(set(SKILL_TOOL_NAME.findall(line)) - names)]
    return rows


TOKEN = re.compile(r"(?<![\w$@])(?:\$(?P<skill>[a-zA-Z][\w-]*)|@(?:[\w-]+:)?(?P<agent>[\w-]+)@[\w-]+)")


def unresolved_tokens(root: Path = ROOT) -> list[str]:
    names = set(skill_names(root))
    agents = {p.stem for p in (root / "agents").glob("*.md")} | {"default"}
    rows = []
    for path in model_facing_files(root):
        fence = None
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if fence:
                if re.fullmatch(r"\s*" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                    fence = None
                continue
            if start := re.match(r"\s*(`{3,}|~{3,})", line):
                fence = start[1]
                continue
            plain = re.sub(r"(`+).*?\1", "", line)
            for token in TOKEN.finditer(plain):
                if token["skill"] in names or token["agent"] in agents:
                    continue
                rows.append(f"{path.relative_to(root)}:{number}: {token[0]}")
    return rows


def main() -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    found = violations()
    stale = stale_exemptions()
    legacy = legacy_loads()
    unresolved = unresolved_names() + unresolved_tokens()
    for row in found + legacy:
        print(f"{row}: use a $name skill token")
    for row in stale:
        print(f"{row}: stale exemption, remove it")
    for row in unresolved:
        print(f"{row}: unknown skill or agent name")
    return 1 if found or legacy or stale or unresolved else 0


if __name__ == "__main__":
    sys.exit(main())
