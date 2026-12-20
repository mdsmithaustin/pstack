import base64
import hashlib
import io
from itertools import product
import json
import os
import shutil
import sys
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import rebuild_workshop as workshop


PUBLISHED = b"""function getBuildTimeUmamiHost() {
  return "https://a.kunchenguid.com";
}
function getBuildTimeUmamiWebsiteID() {
  return "ec110e22-c6db-4987-947c-3de184766708";
}
"""
CLEAN = b"""function getBuildTimeUmamiHost() {
  return "";
}
function getBuildTimeUmamiWebsiteID() {
  return "";
}
"""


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
        lock = self.reference / "project/workshop/package-lock.json"
        lock.parent.mkdir(parents=True)
        lock.write_text(json.dumps({"packages": {
            "": {},
            "node_modules/lavish-axi": {
                "version": "0.1.100", "integrity": integrity,
                "resolved": "https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz",
            },
        }}))
        return path.with_name(digest.hex() + ".tgz")

    def comparison_pair(self, cli=CLEAN, font=b"font"):
        asset = {"dist/whiteboard/font.woff2": b"font"}
        published = self.reference_package({"dist/cli.mjs": PUBLISHED, **asset})
        archive(self.candidate, {"dist/cli.mjs": cli, "dist/whiteboard/font.woff2": font})
        self.enterContext(patch.object(workshop, "RELEASE_SHA256", hashlib.sha256(published.read_bytes()).hexdigest()))
        self.enterContext(patch.object(workshop, "REBUILT_SHA256", hashlib.sha256(self.candidate.read_bytes()).hexdigest()))

    def test_report_accepts_only_the_known_telemetry_difference(self):
        self.comparison_pair()
        workshop.compare(self.reference, self.candidate, self.out)
        report = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(set(report["differences"]), {"dist/cli.mjs"})
        self.assertIn("analytics", report["differences"]["dist/cli.mjs"]["explanation"])
        self.assertEqual(report["published_headers"], report["rebuilt_headers"])

    def test_unrelated_cli_edit_is_unexplained_even_with_matching_archive_pins(self):
        self.comparison_pair(CLEAN + b"unexpected();")
        with self.assertRaisesRegex(ValueError, "Unexplained package differences"):
            workshop.compare(self.reference, self.candidate, self.out)
        report = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(set(report["differences"]), {"dist/cli.mjs"})
        self.assertNotIn("explanation", report["differences"]["dist/cli.mjs"])

    def test_changed_gzip_timestamp_fails_despite_explained_contents(self):
        self.comparison_pair()
        data = bytearray(self.candidate.read_bytes())
        data[4] ^= 1
        self.candidate.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "Unexplained package differences"):
            workshop.compare(self.reference, self.candidate, self.out)
        report = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(report["published_headers"], report["rebuilt_headers"])
        self.assertIn("analytics", report["differences"]["dist/cli.mjs"]["explanation"])
        self.assertIn("Unexpected", report["archive_comparison"])

    def test_report_rejects_changed_asset(self):
        self.comparison_pair(font=b"modified")
        with self.assertRaisesRegex(ValueError, "Unexplained package differences"):
            workshop.compare(self.reference, self.candidate, self.out)
        report = json.loads((self.out / "comparison.json").read_text())
        self.assertEqual(set(report["differences"]), {"dist/cli.mjs", "dist/whiteboard/font.woff2"})

    def test_failed_cli_operations_leave_output_available_for_retry(self):
        commands = (
            ("collect", "collect", 0, []),
            ("source", "rebuild", 1, [str(self.source), "--store-digest", "test"]),
            ("workshop", "rebuild", 1, [str(self.source), "--store-digest", "test"]),
            ("reference", "build_reference", 1, [str(self.reference), "--reference-digest", "test"]),
            ("compare", "compare", 2, [str(self.reference), str(self.candidate)]),
        )
        for command, operation, output_index, args in commands:
            with self.subTest(command=command):
                output = self.root / f"{command}-result"
                invocation = ["rebuild_workshop.py", command, *args, str(output)]
                existing = set(self.root.iterdir())

                def fail(*values):
                    destination = values[output_index]
                    (destination / "partial").write_bytes(b"incomplete")
                    self.assertFalse(output.exists())
                    raise ValueError("trial failed")

                def succeed(*values):
                    destination = values[output_index]
                    (destination / "complete").write_bytes(b"complete")
                    self.assertFalse(output.exists())

                with (patch.object(sys, "argv", invocation),
                      patch.object(workshop, "environment", return_value={}),
                      patch.object(workshop, "toolchain", return_value={}),
                      patch.object(workshop, operation, side_effect=fail)):
                    with self.assertRaisesRegex(ValueError, "trial failed"):
                        workshop.main()
                self.assertEqual(set(self.root.iterdir()), existing, f"{command} left partial output")
                with (patch.object(sys, "argv", invocation),
                      patch.object(workshop, "environment", return_value={}),
                      patch.object(workshop, "toolchain", return_value={}),
                      patch.object(workshop, operation, side_effect=succeed)):
                    workshop.main()
                if command == "workshop":
                    self.assertEqual(output.stat().st_mode & 0o077, 0)
                self.assertEqual((output / "complete").read_bytes(), b"complete")
                self.assertEqual({path.name for path in output.iterdir()}, {"complete"})

    def test_cli_rejects_changed_reference_and_retries_same_output(self):
        identity = {"os": "darwin", "arch": "arm64", "abi": "test"}
        workshop.collect_reference(self.reference, identity)
        digest = workshop.sha256(self.reference / "reference.json")
        project = self.reference / "project/workshop/app.jsx"
        original = project.read_bytes()
        project.write_bytes(b"tampered")
        output = self.root / "retry"
        invocation = ["rebuild_workshop.py", "reference", str(self.reference),
                      "--reference-digest", digest, str(output)]

        def execute(cwd, env, *args, prefix):
            if args == ("node", "build.mjs"):
                (cwd / "editor").mkdir()
                (cwd / "editor/index.html").write_bytes(b"editor")

        with (patch.object(sys, "argv", invocation),
              patch.object(workshop, "environment", return_value={}),
              patch.object(workshop, "toolchain", return_value=identity),
              patch.object(workshop, "offline_prefix", return_value=[]),
              patch.object(workshop, "verify_integrity"),
              patch.object(workshop, "run", side_effect=execute) as run):
            with self.assertRaisesRegex(ValueError, "Reference inputs are incomplete or changed"):
                workshop.main()
            run.assert_not_called()
            self.assertFalse(output.exists())
            project.write_bytes(original)
            workshop.main()
        self.assertEqual((output / "workshop/app.jsx").read_bytes(), original)
        self.assertTrue((output / "editor.json").is_file())

    def test_cli_comparison_rejects_changed_archive_and_retries_same_output(self):
        self.comparison_pair()
        original = self.candidate.read_bytes()
        changed = bytearray(original)
        changed[4] ^= 1
        self.candidate.write_bytes(changed)
        output = self.root / "retry"
        invocation = ["rebuild_workshop.py", "compare", str(self.reference),
                      str(self.candidate), str(output)]
        with patch.object(sys, "argv", invocation):
            with self.assertRaisesRegex(ValueError, "Unexplained package differences"):
                workshop.main()
            self.assertFalse(output.exists())
            self.candidate.write_bytes(original)
            workshop.main()
        self.assertTrue((output / "comparison.json").is_file())

    def test_cli_retries_same_output_after_buffered_stdout_failure(self):
        self.comparison_pair()
        output = self.root / "retry"
        existing = set(self.root.iterdir())
        invocation = ["rebuild_workshop.py", "compare", str(self.reference),
                      str(self.candidate), str(output)]
        reader, writer = os.pipe()
        os.close(reader)
        with patch.object(sys, "argv", invocation):
            with (io.TextIOWrapper(io.FileIO(writer, "w")) as stream,
                  patch.object(sys, "stdout", stream)):
                with self.assertRaises(BrokenPipeError):
                    workshop.main()
            self.assertEqual(set(self.root.iterdir()), existing)
            workshop.main()
        self.assertTrue((output / "comparison.json").is_file())

    def test_cli_preserves_existing_output(self):
        sentinel = self.out / "keep"
        sentinel.write_text("existing")
        invocation = ["rebuild_workshop.py", "collect", str(self.out)]
        with (patch.object(sys, "argv", invocation),
              patch.object(workshop, "collect") as collect):
            with self.assertRaises(SystemExit) as error:
                workshop.main()
            self.assertEqual(error.exception.code, 2)
            collect.assert_not_called()
        self.assertEqual(sentinel.read_text(), "existing")

    def test_cli_preserves_output_created_during_trial(self):
        for contents in (None, b"concurrent"):
            with self.subTest(contents=contents):
                output = self.root / f"concurrent-{contents is not None}"
                invocation = ["rebuild_workshop.py", "collect", str(output)]

                def collect(staged, scratch, env, identity):
                    (staged / "complete").write_bytes(b"trial")
                    output.mkdir()
                    if contents is not None:
                        (output / "keep").write_bytes(contents)

                with (patch.object(sys, "argv", invocation),
                      patch.object(workshop, "environment", return_value={}),
                      patch.object(workshop, "toolchain", return_value={}),
                      patch.object(workshop, "collect", side_effect=collect)):
                    with self.assertRaises(FileExistsError):
                        workshop.main()
                expected = {"keep"} if contents is not None else set()
                self.assertEqual({p.name for p in output.iterdir()}, expected)
                if contents is not None:
                    self.assertEqual((output / "keep").read_bytes(), contents)

    def test_cli_preserves_empty_directory_created_at_publication(self):
        output = self.root / "race"
        existing = set(self.root.iterdir())
        invocation = ["rebuild_workshop.py", "collect", str(output)]
        rename = workshop.rename_exclusive
        competitor = None

        def collect(staged, scratch, env, identity):
            (staged / "complete").write_bytes(b"trial")

        def compete(staged, target):
            nonlocal competitor
            self.assertFalse(output.exists())
            output.mkdir()
            competitor = output.stat()
            rename(staged, target)

        with (patch.object(sys, "argv", invocation),
              patch.object(workshop, "environment", return_value={}),
              patch.object(workshop, "toolchain", return_value={}),
              patch.object(workshop, "collect", side_effect=collect),
              patch.object(workshop, "rename_exclusive", side_effect=compete)):
            with self.assertRaises(FileExistsError):
                workshop.main()
        self.assertEqual(set(self.root.iterdir()), existing | {output})
        self.assertEqual(output.stat().st_ino, competitor.st_ino)
        self.assertEqual(list(output.iterdir()), [])

    def test_reference_tarball_requires_the_locked_integrity(self):
        reference = self.reference_package({"dist/cli.mjs": b"cli"})
        reference.write_bytes(b"substitute")
        with self.assertRaisesRegex(ValueError, "Integrity mismatch"):
            workshop.compare(self.reference, self.candidate, self.out)
        self.assertFalse((self.out / "comparison.json").exists())

    def test_reference_rejects_changed_project_before_installation(self):
        identity = {"os": "darwin", "arch": "arm64", "abi": "test"}
        workshop.collect_reference(self.reference, identity)
        manifest = self.reference / "reference.json"
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        project = self.reference / "project"
        run = self.enterContext(patch.object(workshop, "run"))
        for name in ("workshop/build.mjs", "workshop/app.jsx", "workshop/package-lock.json",
                     "tests/package.json", "tests/package-lock.json"):
            with self.subTest(name=name):
                path = project / name
                original = path.read_bytes()
                path.write_bytes(b"changed")
                out = self.out / path.parent.name / path.name
                with self.assertRaisesRegex(ValueError, "Reference inputs are incomplete or changed"):
                    workshop.build_reference(self.reference, out, self.root, {}, identity, digest)
                path.write_bytes(original)
        manifest.write_text("{}")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            workshop.build_reference(self.reference, self.out, self.root, {}, identity, digest)
        run.assert_not_called()

    def test_collection_rejects_missing_or_altered_tracked_inputs(self):
        for path in workshop.WORKSHOP.iterdir():
            if path.is_file():
                shutil.copyfile(path, self.source / path.name)
        with patch.object(workshop, "WORKSHOP", self.source):
            for name, message in (("app.jsx", "Expected reference file"), ("NOTICE.txt", "SHA-256 mismatch")):
                with self.subTest(name=name):
                    path = self.source / name
                    original = path.read_bytes()
                    if name == "app.jsx":
                        path.unlink()
                    else:
                        path.write_bytes(b"altered")
                    folder = self.reference / name
                    with self.assertRaisesRegex(ValueError, message):
                        workshop.collect_reference(folder, {})
                    self.assertFalse((folder / "reference.json").exists())
                    path.write_bytes(original)

    def test_reference_rejects_injected_directories_and_links_before_installation(self):
        workshop.collect_reference(self.reference, {})
        digest = hashlib.sha256((self.reference / "reference.json").read_bytes()).hexdigest()
        project = self.reference / "project"
        run = self.enterContext(patch.object(workshop, "run"))
        for name in ("workshop/editor/dist/whiteboard", "workshop/editor/dist/design", "tests/node_modules"):
            with self.subTest(name=name):
                path = project / name
                path.mkdir(parents=True)
                with self.assertRaisesRegex(ValueError, "Expected reference file"):
                    workshop.build_reference(self.reference, self.out / path.name, self.root, {}, {}, digest)
                shutil.rmtree(project / Path(name).parts[0] / Path(name).parts[1])
        manifest = project / "tests/package.json"
        manifest.unlink()
        manifest.symlink_to(workshop.TESTS / "package.json")
        with self.assertRaisesRegex(ValueError, "Expected reference file"):
            workshop.build_reference(self.reference, self.out / "link", self.root, {}, {}, digest)
        run.assert_not_called()

    def test_reference_records_measured_target_and_editor(self):
        identity = {"os": "darwin", "arch": "arm64", "abi": "test", "node": "pinned", "npm": "test"}
        workshop.collect_reference(self.reference, identity)
        digest = hashlib.sha256((self.reference / "reference.json").read_bytes()).hexdigest()

        def execute(cwd, env, *args, prefix):
            if args == ("node", "build.mjs"):
                (cwd / "editor").mkdir()
                (cwd / "editor/index.html").write_bytes(b"editor")

        with (patch.object(workshop, "offline_prefix", return_value=[]),
              patch.object(workshop, "verify_integrity"), patch.object(workshop, "run", execute)):
            workshop.build_reference(self.reference, self.out, self.root, {}, identity, digest)
        report = json.loads((self.out / "editor.json").read_text())
        self.assertEqual(report["toolchain"], identity)
        self.assertEqual(report["reference_inventory_sha256"], digest)
        self.assertEqual(report["files"]["index.html"]["sha256"], hashlib.sha256(b"editor").hexdigest())

    def test_workshop_rejects_substituted_patch_before_install(self):
        (self.source / "store").mkdir()
        lock = self.root / "pnpm-lock.yaml"
        lock.write_text("lock")
        manifest = self.source / "store.json"
        workshop.write_json(manifest, {
            "revision": workshop.REVISION, "toolchain": {}, "files": {}, "lock_sha256": workshop.sha256(lock),
        })
        workshop.require_sha256(workshop.PATCH, workshop.PATCH_SHA256)
        changed = self.root / "changed.patch"
        changed.write_bytes(workshop.PATCH.read_bytes() + b"extra")
        scratch = self.root / "scratch"
        scratch.mkdir()
        with (patch.object(workshop, "PATCH", changed),
              patch.object(workshop, "source_inputs", return_value=(self.root, "pnpm")),
              patch.object(workshop, "offline_prefix", return_value=[]),
              patch.object(workshop, "prove_offline"), patch.object(workshop, "run") as run):
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                workshop.rebuild(self.source, self.out, scratch, {}, {}, workshop.sha256(manifest), workshop=True)
            run.assert_not_called()

    def test_workshop_requires_named_passes_even_when_node_exits_successfully(self):
        fixture = self.source / "pilot.cjs"
        fixture.write_text("""
const test = require("node:test");
test("upstream", () => {});
test("pilot", () => {});
test.skip("skipped", () => {});
test.todo("pending");
""")
        env = workshop.environment(self.root)
        workshop.run_workshop_tests(self.source, env, [], fixture.name, expected={"pilot"})
        for name, options in (("missing", []), ("skipped", []), ("pending", []),
                              ("pilot", ["--test-name-pattern=^unmatched"])):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                workshop.run_workshop_tests(self.source, env, [], *options, fixture.name, expected={name})

    def test_workshop_rejects_upstream_instructions_in_packed_guidance(self):
        # WT-4 "Check generated help and agent prompts for instructions to invoke `/lavish` or fetch `lavish-axi` through npx."
        env = workshop.environment(self.root)
        for target in ("README.md", "help", "poll", "client.mjs", "chrome-client.js", "whiteboard/whiteboard.js"):
            commands = [
                "/lavish", "npx lavish-axi", "npx --yes lavish-axi@latest",
                '"/lavish" or "review"', "‘/lavish’", "Use /lavish.",
                '"npx lavish-axi" or "review"', "'npx --package=lavish-axi@1' or 'review'",
                '“npx github:kunchenguid/lavish-axi”', "`npx lavish-axi`.",
                "npx 'lavish-axi@latest'", 'npx --yes "lavish-axi"',
                '"npx" --yes lavish-axi@latest', "'npx' -p lavish-axi -c review",
                "npx --package=lavish-axi -c 'lavish-axi poll review.html'",
                "npx --call 'lavish-axi poll review.html' --package=lavish-axi",
                "npx -c 'lavish-axi poll review.html' -p lavish-axi",
                "npx -p lavish-axi --call 'lavish-axi poll review.html'",
                "npx -p prettier --call 'prettier review.html' -p lavish-axi@latest",
                'npx --package "lavish-axi@latest" -c "lavish-axi poll review.html"',
                "npx -p lavish-axi lavish-axi poll review.html",
                "npx --registry https://registry.npmjs.org lavish-axi",
                'npx "--package=lavish-axi" -c review',
                "npx --yes -p=lavish-axi@latest -c review",
                "npx --p=lavish-axi@latest -c 'lavish-axi poll review.html'",
                "npx --p 'lavish-axi@latest' -c review",
                "npx -p prettier --p=review@npm:lavish-axi -c review",
                "npx --prefix ./tools -- lavish-axi poll review.html",
                "npx -p prettier --package 'lavish-axi' -c review",
                "\n/lavish", "\nnpx lavish-axi", "\r\nnpx --package=lavish-axi -c review",
                'npx --cache "./npm cache" lavish-axi@latest',
                "npx --cache='./npm cache' --package=lavish-axi -c review",
                r"npx --cache ./npm\ cache -p lavish-axi -c review",
                "npx --loglevel error lavish-axi",
                "npx --fetch-retries 2 lavish-axi@latest",
                "npx --proxy http://proxy.example lavish-axi",
                "npx -C './working directory' --fetch-timeout 5000 lavish-axi",
                "npx --package=review@npm:lavish-axi@latest lavish-axi",
                "npx -p prettier -p '@team/review@npm:lavish-axi@1' -c review",
                "npx --yes review@npm:lavish-axi@latest",
                "npx --yes https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz",
                "npx --package=https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz -c review",
                "npx -p 'https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.99.tgz?cache=1' review",
                "npx --yes \\\n  lavish-axi@latest",
                "npx --cache 'a;b' \\\r\n  --package lavish-axi -c review",
            ]
            if target in ("help", "poll"):
                commands.append("Lavish Editor")
            for index, command in enumerate(commands):
                with self.subTest(target=target, command=command):
                    source = self.root / target / str(index)
                    dist = source / "dist"
                    dist.mkdir(parents=True)
                    env["INSTRUCTION"] = "Run " + command
                    cli = f"""
const mode = process.argv.includes('poll') ? 'poll' : 'help'
console.log('PStack Workshop: lavish-axi poll')
if (mode === '{target}') console.log(process.env.INSTRUCTION)
"""
                    (dist / "cli.mjs").write_text(cli)
                    if target.endswith((".js", ".mjs")):
                        script = dist / target
                        script.parent.mkdir(exist_ok=True)
                        script.write_text(f"alert({json.dumps(env['INSTRUCTION'])})")
                    payload = {"dist/" + name: (dist / name).read_bytes() for name in workshop.files(dist)}
                    readme = "PStack Workshop"
                    if target == "README.md":
                        readme += "\n" + env["INSTRUCTION"]
                    archive(self.candidate, {"README.md": readme.encode(), **payload})
                    with self.assertRaisesRegex(ValueError, "Unexpected upstream"):
                        workshop.check_workshop(source, self.candidate, env, [])

    def test_workshop_allows_local_binary_and_unrelated_npx_arguments(self):
        options = workshop.npm_value_options(self.root, workshop.environment(self.root), [])
        for guidance in (
            "npx prettier review.html\nlavish-axi poll review.html",
            '"npx" prettier review.html\nlavish-axi poll review.html',
            "'npx' -p prettier -c 'lavish-axi poll review.html'",
            "npx prettier review.html && lavish-axi poll review.html",
            "npx prettier lavish-axi",
            "npx prettier review.html lavish-axi",
            "npx --fetch-retries 2 prettier review.html lavish-axi",
            "npx --proxy http://proxy.example prettier && lavish-axi poll review.html",
            "npx --package=review@npm:prettier@latest lavish-axi",
            "npx lavish-axi@npm:prettier@latest review.html",
            "npx prettier review@npm:lavish-axi@latest",
            "npx https://registry.npmjs.org/prettier/-/prettier-3.0.0.tgz lavish-axi",
            "npx -p https://example.org/lavish-axi/-/lavish-axi-0.1.100.tgz review",
            "npx prettier https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz",
            "npx ./lavish-axi-0.1.100.tgz",
            "npx --package=prettier lavish-axi poll review.html",
            "npx --p=prettier lavish-axi poll review.html",
            "npx --p prettier -c 'lavish-axi poll review.html'",
            "npx --prefix lavish-axi prettier review.html",
            "npx --prefix=lavish-axi prettier review.html",
            "npx -- prettier --p=lavish-axi",
            "npx --call 'lavish-axi poll review.html' --package=prettier",
            "npx -p prettier -c 'lavish-axi poll review.html'",
            "npx -c 'prettier review.html' && lavish-axi poll review.html",
            "npx --yes lavish-axi-tools",
            "npx lavish-axi/other-project", "npx lavish-axi.tools",
            "npx -p lavish-axi/other-project review", "npx --package=lavish-axi.tools@latest review",
            "npx review@npm:lavish-axi.tools", "npx prettier /lavish/example.html",
            "https://example.org/?next=/lavish", "npx prettier /lavish.html",
            'npx --cache "./npm cache" prettier lavish-axi',
            "npx --loglevel error prettier review.html\nlavish-axi poll review.html",
            "npx --yes \\\n  prettier review.html && lavish-axi poll review.html",
            "npx --cache 'a;b' --package prettier lavish-axi poll review.html",
            "npx --yes\nlavish-axi poll review.html",
            "Use node_modules/lavish-axi and run lavish-axi poll review.html",
        ):
            with self.subTest(guidance=guidance):
                workshop.check_guidance(guidance, options)

    def test_packed_script_guidance_with_escapes_and_github_packages(self):
        # WT-4 "Check generated help and agent prompts for instructions to invoke `/lavish` or fetch `lavish-axi` through npx."
        env = workshop.environment(self.root)
        cli = b"""
if (['setup', 'share', 'export', 'update'].includes(process.argv[2])) {
  console.log('VALIDATION_ERROR')
  process.exit(2)
}
console.log('PStack Workshop: lavish-axi poll')
"""
        rejected = (
            "/lavish",
            r"\u002flavish", r"npx\x20lavish-axi",
            "npx --yes github:kunchenguid/lavish-axi",
            "npx kunchenguid/lavish-axi#main",
            "npx --package=git+https://github.com/kunchenguid/lavish-axi.git#main -c review",
            "npx github:kunchenguid/lavish-axi", "npx kunchenguid/lavish-axi",
            "npx --package=git+https://github.com/kunchenguid/lavish-axi.git",
            "npx -p https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz",
            "npx --package=review@npm:lavish-axi@latest", "npx lavish-axi",
            "npx lavish-axi@github:kunchenguid/lavish-axi",
            "npx -p @team/review@kunchenguid/lavish-axi#main",
            "npx --package=lavish-axi@git+https://github.com/kunchenguid/lavish-axi.git#main -c review",
            "npx review@https://registry.npmjs.org/lavish-axi/-/lavish-axi-0.1.100.tgz",
        )
        allowed = (
            r"\u002flavish-tools", r"npx\x20lavish-axi-tools",
            r"\\u002flavish", r"npx\\x20lavish-axi",
            "npx github:another/lavish-axi", "npx kunchenguid/lavish-axi-tools",
            "npx https://example.org/kunchenguid/lavish-axi.git",
            "npx prettier kunchenguid/lavish-axi",
            "npx lavish-axi@github:another/lavish-axi",
            "npx -p @team/review@kunchenguid/other#main",
            "npx --package=review@git+https://github.com/another/lavish-axi.git#main -c review",
            "npx prettier review@github:kunchenguid/lavish-axi",
            "lavish-axi poll review.html",
            "npx lavish-axi/other-project", "npx --package=lavish-axi.tools review",
            "npx prettier /lavish/example.html", "https://example.org/?next=/lavish",
        )
        templates = ('alert("Run {}")', 'const tip = "Run {}"; const label = "Review";', r'const tip = `Run \`{}\``;')
        for script in ("client.mjs", "chrome-client.js"):
            for index, (template, command) in enumerate(product(templates, (*rejected, *allowed))):
                with self.subTest(script=script, template=template, command=command):
                    source = self.root / script / str(index)
                    (source / "dist").mkdir(parents=True)
                    (source / "dist/cli.mjs").write_bytes(cli)
                    (source / "dist" / script).write_text(template.format(command))
                    archive(self.candidate, {
                        "README.md": b"PStack Workshop", "dist/cli.mjs": cli,
                        "dist/" + script: (source / "dist" / script).read_bytes(),
                    })
                    (source / "test").mkdir()
                    for fixture in ("artifact-sdk-bundle", "chrome-client-queue"):
                        (source / f"test/{fixture}.test.js").touch()
                    with patch.object(workshop, "run_workshop_tests"):
                        if command in rejected:
                            with self.assertRaisesRegex(ValueError, "Unexpected upstream"):
                                workshop.check_workshop(source, self.candidate, env, [])
                        else:
                            workshop.check_workshop(source, self.candidate, env, [])

    def test_npm_metadata_uses_rebuild_environment_and_prefix(self):
        env = workshop.environment(self.root)
        prefix = [sys.executable, "-c", """
import os, pathlib, sys
pathlib.Path("prefix-home").write_text(os.environ["HOME"])
os.execvp(sys.argv[1], sys.argv[1:])
"""]
        with patch.dict(os.environ, {"PATH": "", "NODE_OPTIONS": "--invalid-option"}):
            options = workshop.npm_value_options(self.root, env, prefix)
        self.assertEqual((self.root / "prefix-home").read_text(), env["HOME"])
        self.assertIn("fetch-retries", options)
        self.assertNotIn("yes", options)

    def test_workshop_rejects_unexpected_files_and_agent_registrations(self):
        (self.source / "dist").mkdir()
        (self.source / "dist/client.mjs").write_bytes(b"client")
        for name in ("dist/server.mjs", "plugin.json", "skills/lavish/SKILL.md"):
            with self.subTest(name=name):
                archive(self.candidate, {"dist/client.mjs": b"client", name: b"unexpected"})
                with self.assertRaises(ValueError):
                    workshop.check_workshop(self.source, self.candidate, {}, [])
                shutil.rmtree(self.source / "packed")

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
        lock = self.reference / "project/workshop/package-lock.json"
        lock.write_text(lock.read_text().replace("registry.npmjs.org", "example.com"))
        with self.assertRaisesRegex(ValueError, "Expected a registry tarball"):
            workshop.locked_tarballs((lock.parent,))


if __name__ == "__main__":
    unittest.main()
