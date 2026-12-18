"""Check inline Markdown paths against the tracked tree, including unchanged pages."""

import posixpath
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
INLINE = re.compile(r"(?P<ticks>`+).*?(?P=ticks)|\]\(\s*(?:<(?P<angle>[^>]+)>|(?P<path>[^\s)]+))")


def links(text):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
        elif marker:
            fence = marker[1]
        else:
            for match in INLINE.finditer(line):
                if not match["ticks"]:
                    yield number, match["angle"] or match["path"]


def missing(root, files):
    targets = set(files)
    targets.update(p.as_posix() for name in files for p in Path(name).parents)
    for name in sorted(files):
        if not name.endswith(".md") or name.startswith("evals/promises/testdata/"):
            continue
        for number, url in links((root / name).read_text(encoding="utf-8")):
            path = re.split(r"[?#]", url, maxsplit=1)[0]
            if not path or path == "{url}" or re.match(r"^(?:[a-zA-Z][\w+.-]*:|/)", path):
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(path)))
            if target not in targets:
                yield f"{name}:{number}: missing {target}"


if __name__ == "__main__":
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    errors = list(missing(ROOT, {name for name in tracked if name and (ROOT / name).is_file()}))
    for error in errors:
        print(error, file=sys.stderr)
    sys.exit(bool(errors))
