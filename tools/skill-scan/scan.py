"""Compare local scans of the changed skills with the same scanner on the PR base."""
from collections import Counter
import html
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

RULES = Path(__file__).resolve().with_name("rules")


def changed_skills(base, head="HEAD"):
    if not re.fullmatch("[0-9a-f]{40}", base) or not re.fullmatch("HEAD|[0-9a-f]{40}", head):
        raise ValueError("Expected a full base SHA")
    paths = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z", base, head, "--", "skills/"])
    folders = {Path(*Path(os.fsdecode(p)).parts[:2]) for p in paths.split(b"\0") if p.count(b"/") >= 2}
    return sorted(folders)


def scan(folder):
    if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob("*")):
        raise ValueError(f"Inspect linked files in {folder!r} before scanning")
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "scan.json"
        result = subprocess.run(
            ["skill-scanner", "scan", folder.resolve(), "--trusted-rule-pack", RULES,
             "--format", "json", "--output", report],
            cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        )
        if result.returncode:
            raise RuntimeError(f"Security scanner failed on {folder.name} (exit {result.returncode})")
        result = json.loads(report.read_text())
    if result.get("analyzers_failed") or "static_analyzer" not in result["analyzers_used"]:
        raise ValueError(f"Incomplete security scan for {folder}")
    return result["findings"]


def fingerprint(finding):
    # Ignore line movement, but count additional occurrences of the same rule.
    return (finding["rule_id"], finding["severity"], finding["file_path"], finding.get("snippet"))


def annotations(folder, before, after):
    baseline = Counter(map(fingerprint, before))
    for finding in after:
        key = fingerprint(finding)
        path = folder / (finding["file_path"] or "SKILL.md")
        line = finding["line_number"] or 1
        message = f'{finding["severity"]} {finding["rule_id"]} {finding["title"]}'
        if baseline[key]:
            baseline[key] -= 1
            status = "Existing"
        else:
            status = "New"
            if re.fullmatch(r"[a-zA-Z0-9_./-]+", str(path)) and isinstance(line, int):
                safe = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
                print(f"::warning file={path},line={line}::{safe}")
        yield f"{status} {path}:{line} {message}"


def snapshot(revision, destination):
    if subprocess.check_output(["git", "ls-tree", revision, "--", "skills"]):
        tree = subprocess.check_output(["git", "archive", revision, "skills"])
        with tarfile.open(fileobj=io.BytesIO(tree)) as archive:
            archive.extractall(destination, filter="data")


def main(base, head="HEAD"):
    folders = changed_skills(base, head)
    rows = []
    count = 0
    if folders:
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "base", Path(tmp) / "head"
            snapshot(base, old)
            snapshot(head, new)
            for folder in folders:
                if not (new / folder).exists():
                    continue
                before = scan(old / folder) if (old / folder / "SKILL.md").is_file() else []
                rows.extend(annotations(folder, before, scan(new / folder)))
                count += 1
    print(f"Scanned {count} changed skills. {len(rows)} findings.")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            print(f"### Local static analysis of {count} changed skills", file=stream)
            print("<pre>" + html.escape("\n".join(rows) or "No findings") + "</pre>", file=stream)


if __name__ == "__main__":
    main(*sys.argv[1:])
