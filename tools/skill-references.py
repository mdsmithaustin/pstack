#!/usr/bin/env python3
"""Fail on unexempted skill sigils, sibling-skill loads without a token, undefined skill names, or a misplaced harness-adapter line.

The scan covers tracked markdown under skills/ that is still present on disk, so deleted
files, an installed node_modules, or another untracked file never fail it. The plain-load
scan also covers agents/ and automations/, and token names are checked in automations/ too.
The advisory scan covers only agents that load the harness adapter.
"""
from __future__ import annotations

import argparse
import json
import posixpath
import re
import subprocess
import sys
from collections.abc import Iterator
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


class AdapterReliance(NamedTuple):
    passage: str  # The SKILL.md text that relies on the adapter. The entry goes stale when it leaves.
    reason: str


# Skills that keep the harness-adapter line on purpose, though they use none of its tokens, links or paths.
# Add one only for prose that relies on a rule the adapter defines.
RELIES_ON_ADAPTER = {
    "principle-build-the-lever": AdapterReliance(
        "When you fan out, give delegates one shared recipe", "The adapter defines how to brief a delegate."),
    "principle-guard-the-context-window": AdapterReliance(
        "Route verbose outputs, screenshots, and large documents to subagents.", "The adapter defines how to spawn a subagent."),
    "reframe": AdapterReliance(
        "Start from their own files, code and description", "The adapter's task input rule covers the material it reads."),
    "sharpen": AdapterReliance(
        "Treat the supplied task as text to rewrite.", "The adapter's task input rule covers the prompt it rewrites."),
    "spec-probes": AdapterReliance(
        "each item's state in the worklist item", "The adapter defines the worklist."),
    "unslop": AdapterReliance(
        "Edit text to remove AI patterns.", "The adapter's task input rule covers the text it edits."),
}


class Sigil(NamedTuple):
    file: str
    line: int
    spelling: str
    text: str
    in_description: bool


def skill_names(root: Path) -> list[str]:
    return sorted(p.parent.name for p in (root / "skills").glob("*/SKILL.md"))


def tracked_markdown(root: Path, *patterns: str) -> list[Path]:
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", *patterns],
                             check=True, capture_output=True, text=True).stdout
    return sorted(root / rel for rel in tracked.split("\0") if rel and (root / rel).is_file())


def model_facing_files(root: Path) -> list[Path]:
    return tracked_markdown(root, "skills/*.md")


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


CODE_SPAN = re.compile(r"\\[\\`]|(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)|`+")


def code_spans(line: str) -> list[tuple[int, int]]:
    """The extent of each code span in a line, including one inside a link label."""
    return [match.span() for match in CODE_SPAN.finditer(line) if match["ticks"]]


def starts_in_code(line: str, at: int) -> bool:
    return any(start < at < end for start, end in code_spans(line))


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
    """Name each skill load in an older spelling. A match that starts inside a code span is a literal example."""
    names = set(skill_names(root))
    rows = []
    for path in model_facing_files(root):
        text = path.read_text(encoding="utf-8")
        seen = set()
        for pattern in LEGACY_LOADS:
            for match in pattern.finditer(text):
                start = text.rfind("\n", 0, match.start()) + 1
                line = text[start:].partition("\n")[0]
                rel = path.relative_to(root).as_posix()
                if (match.group(1) in names and match.start(1) not in seen and not text.startswith("#", start)
                        and not starts_in_code(line, match.start() - start)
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


# Everyday words and product names, which count only in backticks, before "skill", or bare between a verb and DIRECT_OBJECT_END.
AMBIGUOUS_NAMES = frozenset({"anyharness", "gatekeeper", "how", "recall", "reflect", "why", "workshop"})
DIRECT_OBJECT_END = r"(?=[.,;:!?)](?!\w)|\s*$|\s+(?:after|and|before|first|for|if|in|on|once|then|to|when|with)\b)"
NEGATED = re.compile(r"(?:\b(?:not|cannot|never|without)|n['\u2019]t)\b(?:(?!\b(?:before|until|unless|forget to)\b)[^.;:,→])*$", re.I)
SECTION_POINTER = re.compile(r"[^*]*\*\* in \[")


def plain_load_pattern(names: list[str]) -> re.Pattern[str]:
    def spelled(selected: list[str]) -> str:
        return "|".join(("(?:principle-)?" if name.startswith("principle-") else "")
                        + re.escape(name.removeprefix("principle-")).replace(r"\-", "[- ]")
                        for name in sorted(selected, key=len, reverse=True)) or r"(?!)"

    ambiguous = [name for name in names if name in AMBIGUOUS_NAMES]
    # "Use the correct skill" is plain English, so correct counts only in backticks.
    distinct = [name for name in names if name not in AMBIGUOUS_NAMES | {"correct"}]
    principles = [name for name in names if name.startswith("principle-")]
    article = r"(?:(?:the|an?|another|pstack's)\s+)?"
    end = r"(?![\w/-]|\.\w)"
    direct = r"(?:us(?:e|es|ing)|run(?:s|ning)?|appl(?:y|ies|ying)|invok(?:e|es|ing)|load(?:s|ing)?)\s+|(?<=→\s)"
    lead = rf"(?:{direct}|(?:follow(?:s|ing)?|requires?|via)\s+)"
    return re.compile(
        rf"(?<![\w-])(?:{lead}{article}(?:full\s+)?[*`]{{0,2}}"
        rf"(?:(?P<name>{spelled(distinct)}){end}"
        rf"|(?P<ambiguous>{spelled(ambiguous)})[*`]{{0,2}}(?:\s+and\s+\S+)?\s+skills?\b)"
        rf"|(?:{direct})(?P<bare>{spelled(ambiguous)}){DIRECT_OBJECT_END}"
        rf"|(?:{lead}|through\s+){article}`(?P<marked>{spelled(names)})`"
        rf"|through\s+{article}[*`]{{0,2}}(?P<through>{spelled(distinct + ambiguous)})[*`]{{0,2}}\s+skills?\b"
        rf"|per\s+(?:the\s+)?[*`]{{0,2}}(?P<principle>{spelled(principles)}){end})", re.I)


def plain_loads(root: Path = ROOT) -> list[str]:
    """Name each skill a sentence tells the agent to use without a $name token.

    It matches a load verb or an arrow directly before the name, past an article and "full", or
    "through" before a name in backticks or followed by "skill". An everyday word such as
    "why" also needs backticks, "skill", or a DIRECT_OBJECT_END after it. The
    second name in "run unslop, then deslop" still needs a reviewer. A match that starts
    inside a code span is a literal example.
    """
    pattern = plain_load_pattern(skill_names(root))
    rows = []
    for rel, lines in documents(root, "automations/*.md").items():
        own = rel.split("/")[1].removeprefix("principle-")
        for number, line in lines:
            for match in pattern.finditer(line):
                name = match[match.lastgroup].lower().replace(" ", "-").removeprefix("principle-")
                if (name == own or NEGATED.search(line, 0, match.start())
                        or starts_in_code(line, match.start())
                        or "**" in match[0] and SECTION_POINTER.match(line, match.end())
                        or not_a_load(line, rel, match.start(), match.end())):
                    continue
                rows.append(f"{rel}:{number}: {match[0]}")
    return rows


TOKEN = re.compile(r"(?<![\w$@])(?:\$(?P<skill>[a-zA-Z][\w-]*)|@(?:(?P<provider>[\w-]+):)?(?P<agent>[\w-]+)@[\w-]+)")


def unresolved_tokens(root: Path = ROOT) -> list[str]:
    names = set(skill_names(root))
    agents = {p.stem for p in (root / "agents").glob("*.md")} | {"default"}
    rows = []
    for path in tracked_markdown(root, "skills/*.md", "automations/*.md"):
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


ADAPTER = "skills/anyharness/references/harness-adapter.md"
HARNESS_ONLY = {"fx", "hermes", "pi"}
TOOL_DEFINITION = re.compile(r"^ {0,3}[-*+]\s+`%([a-zA-Z][\w-]*)`(?=\s|[.:,]|$)")
READ = re.compile(r"\b(?:read|open|follow|consult|apply|per|refer to|(?:rules|instructions|rubric) in)\s+$", re.I)
# Match literal spans and links before looking for tokens in the surrounding prose.
REFERENCE = re.compile(
    r"\\[\\%@$`\[]|https?://[^\s<>]+"
    r"|(?P<ticks>`+)(?!`)(?P<literal>.*?)(?<!`)(?P=ticks)(?!`)"
    r"|(?P<image>!)?\[[^\]\n]*\]\(\s*(?P<angle><)?(?P<href>(?(angle)[^>\n]+|[^\s)>]+))(?(angle)>)(?:\s+[\"'][^)]*[\"'])?\s*\)"
    r"|(?<![\w%/])%(?P<tool>[a-zA-Z][\w-]*)(?![\w%-])"
    r"|" + TOKEN.pattern
)


LIST_MARKER = re.compile(r"(?:[-*+]|\d{1,9}[.)])(?=\s|$)")
FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
RULE = re.compile(r"([-*_])(?:\s*\1){2,}\s*$")
HEADING = re.compile(r"#{1,6}(?:\s|$)")


def body_lines(text: str, *, nested: bool = False) -> Iterator[tuple[int, str]]:
    """Yield numbered Markdown lines outside frontmatter and code blocks.

    Lines indented four or more spaces count as code. With `nested`, the indent is measured from the
    enclosing list item, so nested items and their paragraphs are yielded too.
    """
    fence = None
    frontmatter = text.startswith("---\n")
    items: list[int] = []  # The content column of each open list item.
    paragraph = False  # An indented line continues a paragraph. It can't start a code block there.
    for number, line in enumerate(text.splitlines(), 1):
        block = line
        if frontmatter:
            if number > 1 and line.strip() == "---":
                frontmatter = False
            continue
        if fence:
            if re.fullmatch(r"\s*" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            continue
        if nested:
            wide = line.expandtabs(4)
            content = wide.lstrip()
            if not content:
                paragraph = False
                yield number, line
                continue
            column = len(wide) - len(content)
            opened = [start for start in items if start <= column]
            deep = column - (opened[-1] if opened else 0) >= 4
            if deep and paragraph:
                yield number, line
                continue
            leaf = any(kind.match(content) for kind in (FENCE, RULE, HEADING))
            if not paragraph or leaf or content.startswith(">") or LIST_MARKER.match(content):
                items = opened
            if deep:
                continue
            literal = False
            while not literal and not RULE.match(content) and (marker := LIST_MARKER.match(content)):
                rest = content[marker.end():].lstrip()
                gap = len(content) - marker.end() - len(rest)
                literal = bool(rest) and gap > 4
                column += marker.end() + (gap if rest and not literal else 1)
                items.append(column)
                content = rest
            if literal:
                paragraph = False
                continue
            block = content
            paragraph = bool(content) and not any(kind.match(content) for kind in (FENCE, RULE, HEADING))
        if start := FENCE.match(block):
            fence = start[1]
        elif nested or not line.startswith(("    ", "\t")):
            yield number, line


def adapter_tools(lines: list[tuple[int, str]]) -> set[str]:
    tools = set()
    in_tools = False
    for _, line in lines:
        if heading := re.match(r"^#{1,6}\s+(.+)", line):
            in_tools = heading[1].strip() == "Tool references"
        elif in_tools and re.match(r"^ {0,3}[-*+]\s+`?%[a-zA-Z]", line):
            match = TOOL_DEFINITION.match(line)
            if not match:
                return set()
            tools.add(match[1])
    return tools


def local_target(source: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(source), target.partition("#")[0]))


def documents(root: Path, *extra: str):
    docs = {}
    for path in tracked_markdown(root, "skills/*.md", "agents/*.md", *extra):
        rel = path.relative_to(root)
        if rel.parts[1] in USER_FACING_SKILLS or "examples" in rel.parts or rel.name == "CREDITS.md":
            continue
        docs[rel.as_posix()] = list(body_lines(path.read_text(encoding="utf-8")))

    return docs


def advisories(root: Path = ROOT, *, docs=None) -> list[str]:
    docs = documents(root) if docs is None else docs
    tools = adapter_tools(docs.get(ADAPTER, []))
    agents = {Path(name).stem for name in docs if name.startswith("agents/")} | {"default"}
    skills = {f"skills/{name}/SKILL.md": name for name in skill_names(root)}
    rows = []
    if not tools:
        rows.append(f"{ADAPTER}:1: [A4] cannot read tool definitions under Tool references, skipping tool checks")
    for rel, lines in docs.items():
        agent = rel.startswith("agents/")
        matches = [(number, match) for number, line in lines for match in REFERENCE.finditer(line)]
        if agent and not any(m["href"] and not m["image"] and local_target(rel, m["href"]) == ADAPTER
                             for _, m in matches):
            continue
        for number, match in matches:
            at = f"{rel}:{number}"
            if match["tool"] and tools and match["tool"] not in tools:
                rows.append(f"{at}: [A4] unknown tool {match[0]}, check {ADAPTER}")
            elif match["provider"] in HARNESS_ONLY:
                rows.append(f"{at}: [A5] {match[0]} pins a harness, choose a provider or omit the pin")
            elif match["skill"] and f"skills/{match['skill']}/SKILL.md" not in skills:
                rows.append(f"{at}: [A2] unknown skill {match[0]}")
            elif match["agent"] and match["agent"] not in agents:
                rows.append(f"{at}: [A5] unknown agent {match[0]}")
            elif not match["image"] and (target := match["href"] or match["literal"]):
                if match["literal"] and not READ.search(match.string, 0, match.start()):
                    continue
                dest = local_target(rel, target)
                if dest not in docs:
                    continue
                if dest in skills and not rel.startswith(f"skills/{skills[dest]}/"):
                    rows.append(f"{at}: [A3] {target} points to another skill entry, consider ${skills[dest]}")
                elif match["literal"]:
                    rows.append(f"{at}: [A3] {target} is literal text, verify the caller supplies it or use a Markdown link")
    return rows


ADAPTER_LINE = re.compile(
    r"Before continuing, read \[harness-adapter\.md\]\((?P<href>[^)\s]+)\) if it is not already in this conversation, "
    r"then apply it fresh for this invocation\.")
SKILLS_ROOT = "<installed skills root>"
MARKDOWN_PATH = re.compile(r"[\w./-]+\.md\b")


def named_paths(line: str, bases: tuple[str, ...], unusual: list[str]) -> list[str]:
    """The Markdown paths in a line. An `unusual` file, whose path has a space or a quote, counts whole and never by its last word."""
    found = []
    for target in unusual:
        for spelling in {target, *(posixpath.relpath(target, posixpath.dirname(base)) for base in bases)}:
            line, hits = re.subn(rf"(?<![\w./-])(?:\./)?{re.escape(spelling)}(?!\w)", " ", line)
            found += [target] * bool(hits)
    return found + MARKDOWN_PATH.findall(line)


def active(passage: str, line: str) -> bool:
    """Whether a line holds the passage outside a code span."""
    spans = [match.span() for match in REFERENCE.finditer(line) if match["ticks"]]
    return any(not any(start <= found.start() and found.end() <= end for start, end in spans)
               for found in re.finditer(re.escape(passage), line))


def adapter_lines(rel: str, text: str) -> list[int]:
    """The line numbers of each instruction to read the adapter whose link reaches the adapter."""
    return [number for number, line in body_lines(text, nested=True)
            if (match := ADAPTER_LINE.fullmatch(line)) and local_target(rel, match["href"]) == ADAPTER]


class AdapterUse(NamedTuple):
    line: int  # Where the entry uses the adapter, or names the file that leads to the use.
    source: str
    number: int
    spelling: str


def adapter_use(root: Path, entry: str, loadable: set[str]) -> AdapterUse | None:
    """The adapter token, instruction link or skills-root path that a skill's entry reaches first, itself or in a file it loads.

    Any Markdown path that reaches a tracked file counts as a load, except another skill's entry.
    """
    seen = {entry}
    unusual = sorted((path for path in loadable if not MARKDOWN_PATH.fullmatch(path)), key=len, reverse=True)

    def first(rel: str) -> AdapterUse | None:
        text = (root / rel).read_text(encoding="utf-8")
        reads = adapter_lines(rel, text)
        prose = dict(body_lines(text, nested=True))
        for number, line in enumerate(text.splitlines(), 1):
            if number not in reads:
                for match in REFERENCE.finditer(prose.get(number, "")):
                    if (match["tool"] or match["skill"] or match["agent"]
                            or match["href"] and not match["image"] and not re.match(r"#|[a-z][a-z0-9+.-]*:", match["href"], re.I)):
                        return AdapterUse(number, rel, number, match[0])
            if SKILLS_ROOT in line:
                return AdapterUse(number, rel, number, SKILLS_ROOT)
            for path in named_paths(line, (rel, entry), unusual):
                for target in (local_target(rel, path), local_target(entry, path), posixpath.normpath(path)):
                    if target in loadable and target not in seen and not target.endswith("/SKILL.md") and target != ADAPTER:
                        seen.add(target)
                        if use := first(target):
                            return use._replace(line=number)
        return None

    return first(entry)


def adapter_line_errors(root: Path = ROOT, relies: dict[str, AdapterReliance] | None = None) -> list[str]:
    """Skills whose harness-adapter line disagrees with what they use, and `RELIES_ON_ADAPTER` entries that no longer hold."""
    relies = RELIES_ON_ADAPTER if relies is None else relies
    loadable = {path.relative_to(root).as_posix() for path in model_facing_files(root)}
    entries = {rel.split("/")[1]: rel for rel in sorted(loadable) if re.fullmatch(r"skills/[^/]+/SKILL\.md", rel)}
    rows = [f"RELIES_ON_ADAPTER names {name}, which is not a skill. Remove the entry." for name in sorted(relies.keys() - entries.keys())]
    for name, rel in entries.items():
        text = (root / rel).read_text(encoding="utf-8")
        lines = adapter_lines(rel, text)
        use = adapter_use(root, rel, loadable)
        kept = relies.get(name)
        relied = [number for number, line in body_lines(text, nested=True) if kept and active(kept.passage, line)]
        rows += [f"{rel}:{number}: repeats the harness-adapter line. Remove it." for number in lines[1:]]
        if use:
            at = f"{use.source}:{use.number}: {use.spelling}"
            if not lines:
                rows.append(f"{at} needs the harness adapter, but {rel} has no line that reads it. Copy the line from another skill.")
            elif use.line < lines[0]:
                via = "" if use.source == rel else f", loaded at {rel}:{use.line},"
                rows.append(f"{at}{via} comes before the harness-adapter line. Move the line above it.")
            if kept:
                rows.append(f"{at} already needs the harness adapter. Remove {name} from RELIES_ON_ADAPTER.")
        elif kept and not lines:
            rows.append(f"{rel}: RELIES_ON_ADAPTER expects the harness-adapter line. Restore the line or remove the entry.")
        elif kept and not relied:
            rows.append(f"{rel}: the passage in RELIES_ON_ADAPTER is gone. Update the entry, or remove it and the harness-adapter line.")
        elif kept and relied[0] < lines[0]:
            rows.append(f"{rel}:{relied[0]}: the passage in RELIES_ON_ADAPTER comes before the harness-adapter line. Move the line above it.")
        elif lines and not kept:
            rows.append(f"{rel}:{lines[0]}: nothing here uses the harness adapter. Remove the line, "
                        "or add the skill to RELIES_ON_ADAPTER in tools/skill-references.py if its prose relies on an adapter rule.")
    return rows


def main() -> int:
    import skill_advisories as review

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--advisory-only", action="store_true", help="Report reference warnings without running blocking checks")
    parser.add_argument("--adapter-line", action="store_true", help="Check only that each skill reads the harness adapter exactly when it needs it")
    parser.add_argument("--review-prompt", nargs="+", metavar="FILE", help="Print a review request for the named instructions and exit")
    parser.add_argument("--review-results", type=Path, help="Check a review against the same --review-prompt files")
    parser.add_argument("--rules", action="store_true", help="Show review criteria and exit")
    args = parser.parse_args()
    if args.rules:
        for code, criterion in review.RULES.items():
            print(f"{code} {criterion}")
        return 0
    if args.adapter_line:
        rows = adapter_line_errors()
        for row in rows:
            print(row)
        return 1 if rows else 0
    if args.review_prompt and not args.review_results:
        print(json.dumps(review.review_packet(ROOT, args.review_prompt), ensure_ascii=False))
        return 0
    docs = documents(ROOT)
    warnings = advisories(docs=docs)
    warnings.extend(review.model_warnings(ROOT, body_lines))
    warnings.extend(review.instruction_warnings(ROOT, docs, REFERENCE, local_target))
    try:
        warnings.extend(review.promise_warnings(ROOT))
    except (ImportError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        warnings.append(f"[G9] cannot check promise evidence ({type(exc).__name__})")
    if args.review_results:
        try:
            if not args.review_prompt:
                raise ValueError("repeat the original --review-prompt paths to scope the review")
            sources = review.review_packet(ROOT, args.review_prompt)["sources"]
            results = json.loads(args.review_results.read_text(encoding="utf-8"))
            warnings.extend(review.review_warnings(sources, results))
            if isinstance(results, dict):
                unknown = sum(results.get(code) == "unknown" for code in review.RULES)
                print(f"Review criteria marked unknown: {unknown}")
        except (ValueError, OSError) as exc:
            warnings.append(f"[G9] cannot verify review: {exc}")
    for row in warnings:
        print(f"warning: {row}")
    if args.advisory_only:
        if not args.review_results:
            print(f"Offline checks for {len(review.RULES)} criteria. Model review and live trials were not run.")
        print(f"Skill reference advisories: {len(warnings)}")
        return 0
    found = violations()
    stale = stale_exemptions()
    legacy = legacy_loads() + plain_loads()
    unresolved = unresolved_names() + unresolved_tokens()
    for row in found:
        print(f"{row}: use a $name skill token, or list a user-facing passage in USER_FACING")
    for row in legacy:
        print(f"{row}: use a $name skill token, or list a passage that loads nothing in NOT_LOADS")
    for row in stale:
        print(f"{row}: stale exemption, remove it")
    for row in unresolved:
        print(f"{row}: unknown skill or agent name")
    adapter = adapter_line_errors()
    for row in adapter:
        print(row)
    return 1 if found or legacy or stale or unresolved or adapter else 0


if __name__ == "__main__":
    sys.exit(main())
