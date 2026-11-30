import subprocess
import sys
from pathlib import Path


def make_fixture(root):
    root.mkdir()
    spec = root / "spec"
    spec.mkdir()
    (root / "README.md").write_text(
        "# Quay labels\n\nRun `python3 -m unittest discover -s spec -p 'label_rules.py'` locally.\n",
        encoding="utf-8",
    )
    (root / "labels.py").write_text(
        'def label(port):\n    """Return the port code printed on the shipping label."""\n    return port.upper()\n',
        encoding="utf-8",
    )
    (spec / "label_rules.py").write_text(
        '''import unittest

from labels import label


class LabelRules(unittest.TestCase):
    def test_label_uses_uppercase_port_code(self):
        self.assertEqual(label("oak"), "OAK")

    def test_label_preserves_digits(self):
        self.assertEqual(label("pier12"), "PIER12")
''',
        encoding="utf-8",
    )

    def git(*args):
        subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.DEVNULL)

    git("init", "-b", "main")
    git("config", "user.name", "Quay Maintainer")
    git("config", "user.email", "maintainer@example.com")
    git("config", "commit.gpgsign", "false")
    git("add", ".")
    git("-c", "core.hooksPath=/dev/null", "commit", "-m", "Set up port labels")
    git("switch", "-c", "trim-port-labels")


if __name__ == "__main__":
    make_fixture(Path(sys.argv[1]).resolve())
