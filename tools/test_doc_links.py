import tempfile
import unittest
from pathlib import Path

from check_doc_links import missing


class LocalLinks(unittest.TestCase):
    def check(self, text, *targets):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "docs").mkdir()
            for path in targets:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).touch()
            (root / "docs/start.md").write_text(text, encoding="utf-8")
            return list(missing(root, {"docs/start.md", *targets}))

    def test_deleting_target_breaks_unchanged_guide(self):
        page = "[`/start`](../skills/start/SKILL.md#setup)"
        self.assertFalse(self.check(page, "skills/start/SKILL.md"))
        self.assertEqual(self.check(page), ["docs/start.md:1: missing skills/start/SKILL.md"])

    def test_ignores_examples_but_checks_adjacent_link(self):
        page = """~~~md
[wrong](1)
~~~
```md
[wrong](2)
```
`[wrong](3)` [right](4)
"""
        self.assertEqual(self.check(page), ["docs/start.md:7: missing docs/4"])

    def test_images_directories_fragments_and_external_links(self):
        page = "![screen](a%20b.png) [up](../) [self](#go) [project](https://example.org) [files](<../two words/>)"
        self.assertFalse(self.check(page, "docs/a b.png", "two words/file"))
