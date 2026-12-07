#!/usr/bin/env python3
"""List the earlier test files a task changed or deleted. Run no tests.

A test is approved once a person merges it. Earlier test files are those at the merge base of
HEAD and trunk (origin's default branch), or at --since when there is no trunk. Each one changed
or deleted in the working tree needs a reason line in this task's rows file, passed with --rows:

    test:<path><TAB>"<the spec sentence that requires the change>"

The rows file's first line records the task's start commit. A file that records another start
commit is a leftover from another task, and its reasons count for nothing.

    preserve.py --since <commit> [--rows .audit/<task-slug>/spec-rows.tsv]

Exit 0 when nothing is left to explain, 1 while something is, 2 on a usage error.
The project's own test command runs the tests.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

TEST_FILE = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|[._-](test|spec)s?\.[^/.]+$|Tests?\.[^/.]+$")
START = re.compile(r"\bstart: (\S+)")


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
    """The test files the rows file explains, and a finding when the file belongs to another task."""
    if not rows.is_file():
        raise Usage(f"--rows {rows} is not a file")
    lines = rows.read_text(encoding="utf-8").splitlines() or [""]
    start = START.search(lines[0])
    if not start or commit(start.group(1)) != since:
        recorded = start.group(1) if start else "no start commit"
        return set(), [f"rows file {rows} records {recorded}, not this task's start {since[:12]}: it is a leftover from "
                       "another task, so its reasons count for nothing. Start a fresh rows file for this task"]
    cells = [line.split("\t") for line in lines[1:]]
    return {row[0][5:].strip() for row in cells if row[0].startswith("test:") and len(row) > 1 and quoted(row[1].strip())}, []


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
    for line in git("diff", "--name-status", "--no-renames", base).stdout.splitlines():
        status, path = line.split("\t")
        if status != "A" and TEST_FILE.search(path) and path not in explained:
            verb = "was deleted" if status == "D" else "changed"
            findings.append(f"test {path} {verb}: restore it, or add the line `test:{path}<TAB>\"<the spec sentence that "
                            "requires it>\"` to this task's rows file and pass that file with --rows")

    print(f"preserve: test files compared against {named} ({base[:12]})")
    for line in findings:
        print(f"- {line}")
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
