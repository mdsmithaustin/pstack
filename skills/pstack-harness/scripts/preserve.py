#!/usr/bin/env python3
"""List what a task changed that an earlier approval covers. Run no tests.

A spec the user gave is approved when given. A test is approved once a person merges it.

Rows: `.pstack/spec-rows.md` at --since against the working tree. Each earlier row that changed or
is gone needs a row whose `supersedes:` names its id.

Test files: with a trunk (origin's default branch), the test files at the merge base of HEAD and
trunk. Without one, the test files at --since. Each one changed or deleted in the working tree needs
an item added since that base:

    - test: <path>
      reason: "<the spec sentence that requires the change>"

    preserve.py --since <commit>

Exit 0 when nothing is left to explain, 1 while something is, 2 on a usage error.
The project's own test command runs the tests.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROWS = ".pstack/spec-rows.md"
FIELD = re.compile(r"^(?:- |\s+)(id|quote|input|expect|supersedes|test|reason):[ \t]*(.*)$")
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|[._-](test|spec)s?\.[^/.]+$|Tests?\.[^/.]+$")
COMPARED = ("quote", "input", "expect")


class Usage(Exception):
    pass


def git(*args, check=True):
    done = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and done.returncode:
        raise Usage(done.stderr.strip() or f"git {' '.join(args)} failed")
    return done


def parse(text):
    """The file's items in order: each a dict of its fields. A heading ends the item above it."""
    items, item, key = [], None, None
    for line in text.splitlines():
        field = FIELD.match(line)
        if line.startswith("#"):
            item = key = None
        elif field and (line.startswith("- ") or item is not None):
            if line.startswith("- "):
                item = {}
                items.append(item)
            key = field.group(1)
            item[key] = field.group(2).strip()
        elif item is not None and key and line[:1] in (" ", "\t") and line.strip():
            item[key] += "\n" + line.strip()
    return items


def rows_at(commit):
    shown = git("show", f"{commit}:{ROWS}", check=False)
    return parse(shown.stdout) if shown.returncode == 0 else []


def quoted(text):
    return len(text) > 2 and text.startswith('"') and text.endswith('"')


def same(a, b):
    return all(" ".join(a.get(name, "").split()) == " ".join(b.get(name, "").split()) for name in COMPARED)


def malformed(items):
    found, seen = [], set()
    for item in items:
        if "test" in item:
            continue
        name = item.get("id", "")
        if not name or name in seen:
            found.append(f"row {name or '(no id)'}: every row needs an id of its own")
        seen.add(name)
        expect = item.get("expect", "")
        if not quoted(item.get("quote", "")) or not expect or not (expect.startswith("GAP") or item.get("input")):
            found.append(f"row {name or '(no id)'}: needs a double-quoted `quote:`, an `input:`, and an `expect:` (or `expect: GAP: <question>`)")
    return found


def trunk_base():
    head = git("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False).stdout.strip()
    for ref in filter(None, (head, "origin/main", "origin/master")):
        if git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", check=False).returncode == 0:
            return git("merge-base", "HEAD", ref).stdout.strip(), f"the merge base with {ref}"
    return None


def check(since):
    if git("rev-parse", "--verify", "-q", f"{since}^{{commit}}", check=False).returncode:
        raise Usage(f"--since {since!r} names no commit in this repository")
    rows_file = Path(git("rev-parse", "--show-toplevel").stdout.strip()) / ROWS
    now = parse(rows_file.read_text(encoding="utf-8")) if rows_file.is_file() else []
    findings = malformed(now)
    current = {item["id"]: item for item in now if "id" in item}
    superseded = {name for item in now for name in re.split(r"[,\s]+", item.get("supersedes", "")) if name}
    earlier = [item for item in rows_at(since) if "id" in item]
    for row in earlier:
        if row["id"] in superseded:
            continue
        if row["id"] not in current:
            findings.append(f"row {row['id']} was removed: restore it, or add a row with `supersedes: {row['id']}` quoting the sentence that replaces it")
        elif not same(row, current[row["id"]]):
            findings.append(f"row {row['id']} changed: restore it, or add a row with `supersedes: {row['id']}` quoting the sentence that replaces it")

    base, named = trunk_base() or (since, "the start commit (no trunk)")
    before = rows_at(base)
    explained = {item["test"] for item in now if quoted(item.get("reason", "")) and item not in before}
    changed = [line.split("\t") for line in git("diff", "--name-status", "--no-renames", base).stdout.splitlines()]
    tests = [(status, path) for status, path in changed if status != "A" and TEST_FILE.search(path) and path != ROWS]
    for status, path in tests:
        if path not in explained:
            verb = "was deleted" if status == "D" else "changed"
            findings.append(f"test {path} {verb}: restore it, or add `- test: {path}` with a double-quoted `reason:` under this task's heading in {ROWS}")

    print(f"preserve: rows at {since[:12]}: {len(earlier)}; test files compared against {named} ({base[:12]})")
    for line in findings:
        print(f"- {line}")
    print(f"{len(findings)} to resolve. The project's own test command runs the tests; this script ran none.")
    return 1 if findings else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", required=True, help="the task's start commit, or `no commits`")
    args = parser.parse_args(argv)
    if args.since == "no commits":
        print("preserve: no start commit, so nothing earlier to preserve.")
        return 0
    try:
        return check(args.since)
    except Usage as error:
        print(f"preserve.py: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
