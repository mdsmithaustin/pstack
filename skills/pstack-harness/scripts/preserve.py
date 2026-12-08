#!/usr/bin/env python3
"""List each earlier test a task changed or removed. Run no tests.

A test is approved once a person merges it. Earlier tests are those at the merge base of HEAD and
trunk (origin's default branch), or at --since when there is no trunk. In a Python test file each
named definition counts on its own: a test function, a method as `Class::name`, and a fixture,
helper, or module value the tests share. Tests only added count for nothing. A Python file that
does not parse, and a test file in another language, count as one whole file.

Each changed or removed item needs its own reason line in this task's rows file, passed with --rows:

    test:<path>::<name><TAB>"<the spec sentence that forbids the input it sent, or replaces its result>"<TAB><that input>
    test:<path><TAB>"<the spec sentence that requires changing the file>"           (a whole file)

The rows file's first line records the task's start commit. A file that records another start
commit is a leftover from another task, and its reasons count for nothing.

    preserve.py --since <commit> [--rows .audit/<task-slug>/spec-rows.tsv]

Exit 0 when nothing is left to explain, 1 while something is, 2 on a usage error.
The project's own test command runs the tests.
"""
import argparse
import ast
import copy
import re
import subprocess
import sys
from pathlib import Path

TEST_FILE = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|[._-](test|spec)s?\.[^/.]+$|Tests?\.[^/.]+$")
START = re.compile(r"\bstart: (\S+)")
SPEC_ROWS = Path(__file__).resolve().parents[2] / "poteto-mode/references/spec-rows.md"


class Usage(Exception):
    pass


def git(*args, check=True):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and done.returncode:
        raise Usage(done.stderr.strip() or f"git {' '.join(args)} failed")
    return done


def quoted(text):
    return len(text) > 2 and text.startswith('"') and text.endswith('"')


def commit(name):
    done = git("rev-parse", "-q", "--verify", f"{name}^{{commit}}", check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def reasons(rows, since):
    """The items the rows file explains, and a finding when the file cannot count."""
    if not rows.is_file():
        raise Usage(f"--rows {rows} is not a file")
    lines = rows.read_text(encoding="utf-8").splitlines() or [""]
    start = START.search(lines[0])
    if not start:
        return set(), [f"rows file {rows} lacks its first line, `# source: <spec path><TAB>start: {since}`, so its reasons "
                       "count for nothing. Add that line above the header"]
    if commit(start.group(1)) != since:
        return set(), [f"rows file {rows} records {start.group(1)}, not this task's start {since[:12]}: it is a leftover from "
                       "another task, so its reasons count for nothing. Start a fresh rows file for this task"]
    cells = [line.split("\t") + ["", ""] for line in lines[1:]]
    return {row[0][5:].strip() for row in cells if row[0].startswith("test:") and quoted(row[1].strip())
            and ("::" not in row[0] or row[2].strip())}, []


def name_of(node):
    targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
    return getattr(node, "name", None) or ", ".join(ast.unparse(target) for target in targets if target)


def definitions(source):
    """A Python file's code by name, `Class::name` inside a class, with imports left out and unnamed statements
    under "". None when the file does not parse."""
    try:
        body = ast.parse(source).body
    except (SyntaxError, ValueError):
        return None
    found = {}
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.ClassDef):
            named = [member for member in node.body if name_of(member)]
            for member in named:
                found[f"{node.name}::{name_of(member)}"] = ast.dump(member)
            node = copy.copy(node)
            node.body = [member for member in node.body if member not in named]
        found[name_of(node)] = found.get(name_of(node), "") + ast.dump(node)
    return found


def changes(base, path, status, top):
    """Each earlier item of one test file that changed or was removed: a named definition, or else the whole file."""
    whole = [(f"earlier test file {path}", path, "was deleted" if status == "D" else "changed")]
    if not path.endswith(".py"):
        return whole
    current = top / path
    before = definitions(git("show", f"{base}:{path}").stdout)
    after = definitions(current.read_text(encoding="utf-8")) if current.is_file() else {}
    if before is None or after is None:
        return whole
    return [(f"earlier test {path}::{name}" if name else f"earlier code outside the named definitions of {path}",
             f"{path}::{name}" if name else path, "was removed" if name not in after else "changed")
            for name, code in before.items() if after.get(name) != code]


def trunk_base():
    head = git("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False).stdout.strip()
    for ref in filter(None, (head, "origin/main", "origin/master")):
        if commit(ref):
            return git("merge-base", "HEAD", ref).stdout.strip(), f"the merge base with {ref}"
    return None


def check(since, rows):
    start = commit(since)
    if not start:
        raise Usage(f"--since {since!r} names no commit in this repository")
    explained, findings = reasons(rows, start) if rows else (set(), [])
    base, named = trunk_base() or (start, "the start commit (no trunk)")
    top, noted = Path(git("rev-parse", "--show-toplevel").stdout.strip()), len(findings)
    for line in git("diff", "--name-status", "--no-renames", base).stdout.splitlines():
        status, path = line.split("\t")
        if status != "A" and TEST_FILE.search(path):
            for label, item, verb in changes(base, path, status, top):
                if item not in explained:
                    findings.append(f"{label} {verb}: restore it, or give it its own reason line")

    print(f"preserve: earlier tests compared against {named} ({base[:12]})")
    for line in findings:
        print(f"- {line}")
    if len(findings) > noted:
        print("A reason line for one test is `test:<path>::<name>`, a tab, the double-quoted spec sentence that forbids the "
              "input that test sent or replaces its result, a tab, and that input. A whole file's line is `test:<path>`, "
              f"a tab, and the sentence. Judge each sentence per The preserve check in {SPEC_ROWS}, then pass this task's "
              "rows file with --rows.")
    print(f"{len(findings)} to resolve. The project's own test command runs the tests; this script ran none.")
    return 1 if findings else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", required=True, help="the task's start commit, or `no commits`")
    parser.add_argument("--rows", type=Path, help="this task's rows file, which holds its reason lines")
    args = parser.parse_args(argv)
    if args.since == "no commits":
        print("preserve: no start commit, so nothing earlier to preserve.")
        return 0
    try:
        return check(args.since, args.rows)
    except Usage as error:
        print(f"preserve.py: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
