from collections import Counter
from pathlib import Path
import re
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
NAMES = {
    "refs/tags/no-mistakes-abandoned/": "refs/tags/pstack-gatekeeper/abandoned/",
    "pstack-nm": "pstack-gatekeeper",
    "NM_": "PSTACK_GATEKEEPER_",
    "NO_MISTAKES_": "PSTACK_GATEKEEPER_",
    "no-mistakes": "pstack-gatekeeper",
}
TOKEN = re.compile(r"(?<!kunchenguid/)(?<![\w])(" + "|".join(map(re.escape, NAMES)) + ")")
LITERAL = re.compile(r'//[^\n]*|/\*.*?\*/|`[^`]*`|"(?:\\.|[^"\\])*"', re.S)


def isolate(source):
    shutil.copyfile(source / '.github/actions/require-no-mistakes/verify.py', source / 'stock-verify.py')
    for name in ("fixtures.patch", "publication.patch"):
        subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", HERE / name], cwd=source, check=True)
    counts = Counter()

    def rename(match):
        counts[match[0]] += 1
        return NAMES[match[0]]

    def literal(match):
        if match[0].startswith("/"):
            return match[0]
        return TOKEN.sub(rename, match[0])

    for base in ("internal", "cmd/no-mistakes"):
        for path in (source / base).rglob("*.go"):
            if path.name.endswith("_test.go") or path.name in ("pstack_preflight.go", "pr_ownership.go"):
                continue
            text = path.read_text()
            updated = LITERAL.sub(literal, text)
            if updated != text:
                path.write_text(updated)
    if counts != {"no-mistakes": 266, "NM_": 70, "NO_MISTAKES_": 27, "pstack-nm": 13,
                  "refs/tags/no-mistakes-abandoned/": 2}:
        raise ValueError(f"Unexpected isolated name counts {counts}")
    subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", HERE / "storage.patch", HERE / "policy.patch",
                    HERE / "policy-test.patch"],
                   cwd=source, check=True)
