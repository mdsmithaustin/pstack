import base64
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import rebuild_workshop as workshop


def archive(path, contents):
    with tarfile.open(path, "w:gz") as tar:
        for name, data in contents.items():
            member = tarfile.TarInfo("package/" + name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))


class RebuildWorkshop(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.reference = self.root / "reference"
        self.reference.mkdir()
        self.source = self.root / "source"
        self.source.mkdir()
        self.out = self.root / "result"
        self.out.mkdir()
        self.candidate = self.root / "candidate.tgz"

    def reference_package(self, contents):
        path = self.reference / "archive.tgz"
        archive(path, contents)
        digest = hashlib.sha512(path.read_bytes()).digest()
        integrity = "sha512-" + base64.b64encode(digest).decode()
        path.rename(self.reference / (digest.hex() + ".tgz"))
        lock = self.source / "package-lock.json"
        lock.write_text(json.dumps({"packages": {
            "": {},
            "node_modules/lavish-axi": {
                "version": "0.1.100", "integrity": integrity,
                "resolved": "https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz",
            },
        }}))
        patcher = patch.object(workshop, "WORKSHOP", self.source)
        patcher.start()
        self.addCleanup(patcher.stop)
        return path.with_name(digest.hex() + ".tgz")

    def test_report_accepts_only_the_known_telemetry_difference(self):
        text = "".join(f'function {name}() {{\n  return "{value}";\n}}\n'
                       for name, value in workshop.TELEMETRY.items())
        rebuilt = text
        for value in workshop.TELEMETRY.values():
            rebuilt = rebuilt.replace(value, "")
        self.reference_package({"dist/cli.mjs": text.encode(), "dist/whiteboard/font.woff2": b"font"})
        archive(self.candidate, {"dist/cli.mjs": rebuilt.encode(), "dist/whiteboard/font.woff2": b"font"})
        workshop.compare(self.reference, self.candidate, self.out)
        report = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(set(report["differences"]), {"dist/cli.mjs"})
        self.assertIn("analytics", report["differences"]["dist/cli.mjs"]["explanation"])
        self.assertEqual(report["published_headers"], report["rebuilt_headers"])

    def test_report_rejects_missing_or_changed_asset(self):
        self.reference_package({"dist/cli.mjs": b"cli", "dist/whiteboard/font.woff2": b"font"})
        archive(self.candidate, {"dist/cli.mjs": b"modified"})
        with self.assertRaisesRegex(ValueError, "Unexplained package differences"):
            workshop.compare(self.reference, self.candidate, self.out)
        report = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(set(report["differences"]), {"dist/cli.mjs", "dist/whiteboard/font.woff2"})

    def test_reference_tarball_requires_the_locked_integrity(self):
        reference = self.reference_package({"dist/cli.mjs": b"cli"})
        reference.write_bytes(b"substitute")
        with self.assertRaisesRegex(ValueError, "Integrity mismatch"):
            workshop.compare(self.reference, self.candidate, self.out)
        self.assertFalse((self.out / "comparison.json").exists())

    def test_missing_and_substituted_store_fail_before_build(self):
        store = self.source / "store"
        store.mkdir()
        dependency = store / "dependency"
        dependency.write_bytes(b"locked dependency")
        manifest = self.source / "store.json"
        workshop.write_json(manifest, {
            "toolchain": {"node": "pinned"}, "revision": workshop.REVISION, "files": workshop.files(store),
        })
        digest = workshop.sha256(manifest)
        for substitute in (None, b"changed dependency"):
            with self.subTest(substitute=substitute):
                dependency.unlink(missing_ok=True)
                if substitute is not None:
                    dependency.write_bytes(substitute)
                with self.assertRaisesRegex(ValueError, "store is incomplete or changed"):
                    workshop.rebuild(self.source, self.out, self.root, {}, {"node": "pinned"}, digest)
                self.assertEqual(list(self.out.iterdir()), [])

    def test_substituted_store_manifest_fails_before_build(self):
        (self.source / "store.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            workshop.rebuild(self.source, self.out, self.root, {}, {}, "0" * 64)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_current_locks_include_all_optional_packages(self):
        tarballs = workshop.locked_tarballs((workshop.WORKSHOP, workshop.TESTS))
        self.assertEqual(len(tarballs), 189)
        urls = {url for url, _ in tarballs.values()}
        self.assertTrue(any("/darwin-arm64/" in url for url in urls))
        self.assertTrue(any("/linux-x64/" in url for url in urls))

    def test_lock_refuses_non_registry_tarball(self):
        self.reference_package({"dist/cli.mjs": b"cli"})
        lock = self.source / "package-lock.json"
        lock.write_text(lock.read_text().replace("registry.npmjs.org", "example.com"))
        with self.assertRaisesRegex(ValueError, "Expected a registry tarball"):
            workshop.locked_tarballs((self.source,))


if __name__ == "__main__":
    unittest.main()
