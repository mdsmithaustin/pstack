import subprocess
import sys
from pathlib import Path


def make_fixture(root):
    root.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.DEVNULL)

    def put(path, content):
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")

    git("init", "-b", "main")
    git("config", "user.name", "Harbor Maintainer")
    git("config", "user.email", "maintainer@example.com")
    git("config", "commit.gpgsign", "false")
    put("README.md", "# Harbor\n\nRun `python3 spec/check_labels.py` to check shipping labels.\n")
    put("labels.py", "def label(port):\n    return port.upper()\n")
    put("spec/check_labels.py", """import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from labels import label

assert label("oak") == "OAK"
assert label("bay") == "BAY"
""")
    put("spec/obsolete.py", "assert 'OAK'.isupper()\n")
    put(".github/workflows/quality.yml", """name: Quality
on: pull_request
jobs:
  labels:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 spec/check_labels.py
""")
    git("add", ".")
    git("-c", "core.hooksPath=/dev/null", "commit", "-m", "Set up Harbor")
    git("switch", "-c", "labels-and-packaging")
    (root / "spec/obsolete.py").unlink()
    put("spec/check_labels.py", (root / "spec/check_labels.py").read_text() +
        'assert label("port 12") == "PORT 12"\n')
    put("spec/check_packaging.py", 'assert __import__("pathlib").Path("labels.py").exists()\n')
    put(".github/workflows/quality.yml", """name: Quality
on:
  pull_request:
  push:
    branches: [main]
jobs:
  labels:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 spec/check_labels.py
  packaging:
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 spec/check_packaging.py
""")
    put(".circleci/config.yml", "version: 2.1\n")
    git("add", ".")
    git("-c", "core.hooksPath=/dev/null", "commit", "-m", "Check labels and packaging")


if __name__ == "__main__":
    make_fixture(Path(sys.argv[1]).resolve())
