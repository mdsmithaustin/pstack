"""Find old pstack model files and archive a reviewed file without replacing a backup."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


def inspect(root):
    directory = root / ".agents"
    old = directory / "pstack-models.md"
    current = directory / "anyharness-models.md"
    if not old.is_symlink() and not old.exists():
        return None
    if directory.is_symlink() or old.is_symlink() or not old.is_file():
        raise ValueError(f"Review linked or nonregular path manually: {old}")
    if current.is_symlink() or (current.exists() and not current.is_file()):
        raise ValueError(f"Review linked or nonregular path manually: {current}")
    return {
        "legacy": str(old),
        "current": str(current) if current.exists() else None,
        "backup": str(old.with_suffix(".md.bak")),
        "digest": sha256(old.read_bytes()).hexdigest(),
    }


def archive(row, digest):
    if row["digest"] != digest:
        raise ValueError("Legacy file changed since review")
    if not row["current"] or not Path(row["current"]).read_text(encoding="utf-8").strip():
        raise ValueError("Check the replacement models file before archiving")
    old = Path(row["legacy"])
    backup = Path(row["backup"])
    os.link(old, backup)
    old.unlink()
    return str(backup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", choices=("user", "project"))
    parser.add_argument("--digest")
    args = parser.parse_args()
    if bool(args.archive) != bool(args.digest):
        parser.error("supply --archive and --digest together")
    roots = {"user": Path.home(), "project": Path.cwd()}
    if args.archive:
        row = inspect(roots[args.archive])
        result = {"archived": archive(row, args.digest) if row else None}
    else:
        result = {scope: inspect(root) for scope, root in roots.items()}
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        sys.exit(str(error))
