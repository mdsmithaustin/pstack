"""Every toolchain version declared in this repository agrees with toolchain.json."""
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = json.loads((ROOT / "toolchain.json").read_text())
MINIMUM, PIN = TOOLCHAIN["minimum"], TOOLCHAIN["pin"]
STATED = re.compile(r"\b(Python|Node|npm|Bun|Deno) (?:v?(\d+(?:\.\d+)*)(?:\+| or (?:later|newer))|`?>= ?v?(\d+(?:\.\d+)*))")
# Recorded runs and eval inputs keep the versions they were written with.
HISTORY = re.compile(r"evals/promises/results/|evals/[^/]+/cases/")
VERSION = r"(\d+(?:\.\d+)+)"
RELEASE_WORKFLOW = ".github/workflows/integration-build.yml"
UV_INSTALL = "python3 -m pip install --require-hashes -r tools/uv-requirements.txt".split()

# Public statements that are not phrased as "X or later". (document, pattern with one group, expected value)
DOCUMENTS = [
    ("CONTRIBUTING.md", r"CI uses Python (\S+),", MINIMUM["python"]),
    ("CONTRIBUTING.md", r"CI uses .*?Bun (\S+),", MINIMUM["bun"]),
    ("CONTRIBUTING.md", rf"CI uses .*?Node {VERSION}", MINIMUM["node"]),
    ("CONTRIBUTING.md", rf"its bundled npm {VERSION}", MINIMUM["npm"]),
    ("CONTRIBUTING.md", rf"`uv` on PATH with Python {VERSION}", MINIMUM["python"]),
    ("CONTRIBUTING.md", rf"installs/python/{VERSION}/", PIN["python-grader"]),
    ("evals/promises/README.md", rf"installs/python/{VERSION}", PIN["python-grader"]),
    ("tools/integrations/gate.md", rf"exactly Go {VERSION}", PIN["go"]),
    ("docs/stock-handoff-probe.md", rf"Go {VERSION}", PIN["go"]),
    ("docs/integration-build.md", rf"Substitute `python{VERSION}`", MINIMUM["python"]),
    ("docs/integration-build.md", rf"Go {VERSION}", PIN["go"]),
    ("docs/integration-build.md", rf"native Node {VERSION}|Node {VERSION}, npm", PIN["node-release"]),
    ("CONTRIBUTING.md", rf"integration job uses Node {VERSION}", PIN["node-release"]),
    ("skills/setup-pstack/SKILL.md", rf"native Node {VERSION}", PIN["node-release"]),
    ("skills/workshop/references/interactive-workshop.md", rf"native Node {VERSION}", PIN["node-release"]),
    ("skills/poteto-mode/scripts/watch-pr/README.md", rf"`python3` version {VERSION}", MINIMUM["python"]),
    ("PORTING.md", rf"pin Node {VERSION}", MINIMUM["node"]),
    ("PORTING.md", rf"test_subagents\.py'` with Python {VERSION}", MINIMUM["python"]),
    ("tests/workshop/README.md", rf"Node {VERSION}", PIN["node-release"]),
    ("skills/pr-recap/references/sketch.md", rf"bun@{VERSION}", MINIMUM["bun"]),
    ("skills/pr-recap/SKILL.md", rf"bun@{VERSION}", MINIMUM["bun"]),
    ("README.md", rf"skills@{VERSION}", PIN["skills"]),
]


def parts(version, width=3):
    return tuple(int(part) for part in (version.split(".") + ["0", "0"])[:width])


def below(version):
    """The newest version older than `version`."""
    numbers = list(parts(version))
    index = max(i for i, number in enumerate(numbers) if number)
    numbers[index] -= 1
    numbers[index + 1:] = [99] * (2 - index)
    return ".".join(map(str, numbers))


def tracked(*paths):
    names = subprocess.check_output(["git", "ls-files", "-z", *paths], cwd=ROOT, text=True).split("\0")
    return [name for name in names if name]


def load(path):
    spec = importlib.util.spec_from_file_location("toolchain_subject", ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def node_claims(**values):
    script = "".join(f"Object.defineProperty(process{'.versions' if key == 'node' else ''},'{key}',{{value:'{value}'}});"
                     for key, value in values.items())
    return ["--import", "data:text/javascript," + quote(script)]


def stub(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return path


class Documents(unittest.TestCase):
    def test_listed_statements_match(self):
        for name, pattern, expected in DOCUMENTS:
            with self.subTest(file=name, pattern=pattern):
                found = [next(filter(None, match.groups())) for match in
                         re.finditer(pattern, (ROOT / name).read_text())]
                self.assertTrue(found, "No match. Update DOCUMENTS when a statement moves.")
                self.assertEqual(set(found), {expected})

    def test_stated_minimums_match(self):
        """Matt, 2026-12-31: "one number everywhere"."""
        stated = 0
        for name in tracked("*.md"):
            if HISTORY.match(name) or (ROOT / name).is_symlink() or not (ROOT / name).is_file():
                continue
            for tool, later, bounded in STATED.findall((ROOT / name).read_text()):
                stated += 1
                with self.subTest(file=name, tool=tool):
                    self.assertEqual(later or bounded, MINIMUM[tool.lower()])
        self.assertGreater(stated, 0)


class Declarations(unittest.TestCase):
    def test_module_constants_match(self):
        image = f"python:{PIN['python-image']}-slim@"
        for name, constant, expected in (
                ("evals/canon/oracles/shared.py", "IMAGE", image),
                ("evals/port-value/study.py", "IMAGE", image),
                ("evals/verify-commands/oracles/check_plan.py", "IMAGE", image),
                ("tools/check_stock_handoff.py", "IMAGE", f"python:{PIN['python-image']}-bookworm"),
                ("tools/integrations/gate.py", "GO", f"go{PIN['go']}"),
                ("tools/probe-subagent-install.py", "INSTALLER", f"skills@{PIN['skills']}")):
            with self.subTest(file=name), patch.object(sys, "path", [str((ROOT / name).parent), *sys.path]):
                value = runpy.run_path(str(ROOT / name))[constant]
                self.assertEqual(value[:len(expected)], expected)

    def test_taste_replay_runs_the_pinned_image(self):
        with patch.object(sys, "path", [str(ROOT / "evals/promises"), *sys.path]):
            domain = load("evals/promises/taste/domain.py")
        done = subprocess.CompletedProcess([], 0, stdout="{}")
        with patch.object(domain.subprocess, "run", return_value=done) as run:
            domain.replay(ROOT)
        self.assertIn(f"python:{PIN['python-image']}-slim", run.call_args.args[0])

    def test_native_grader_paths_use_the_pinned_runtimes(self):
        code = "from harnesses import claude_code as c; print(c.NODE_ROOT.name, c.PYTHON_ROOT.name)"
        found = subprocess.check_output([sys.executable, "-c", code], cwd=ROOT / "evals/promises", text=True)
        self.assertEqual(found.split(), [PIN["node-grader"], PIN["python-grader"]])

    def test_generated_and_contract_records_match(self):
        data = "skills/poteto-mode/scripts/no-mistakes/"
        with self.subTest(file=data + "gatekeeper.json"):
            self.assertEqual(json.loads((ROOT / data / "gatekeeper.json").read_text())["go"], PIN["go"])
        with self.subTest(file=data + "build-inputs.json"):
            inputs = json.loads((ROOT / data / "build-inputs.json").read_text())["inputs"]
            self.assertEqual(inputs["runtime"], {"python": f">={MINIMUM['python']}"})
            self.assertEqual((inputs["toolchain"]["go"], inputs["toolchain"]["python"]),
                             (PIN["go"], MINIMUM["python"]))

    def test_inventory_accepts_only_the_minimum_node_engine(self):
        with patch.object(sys, "path", [str(ROOT / "tools/integrations"), *sys.path]):
            inventory = load("tools/integrations/inventory.py")
        manifest = Path(inventory.TEST_LOCK).with_name("package.json")
        for node, accepted in ((MINIMUM["node"], True), (below(MINIMUM["node"]), False)):
            with self.subTest(file="tools/integrations/inventory.py", node=node), tempfile.TemporaryDirectory() as tmp:
                package = json.loads((ROOT / manifest).read_text())
                lock = json.loads((ROOT / inventory.TEST_LOCK).read_text())
                package["engines"] = lock["packages"][""]["engines"] = {"node": f">={node}"}
                for path, value in ((manifest, package), (Path(inventory.TEST_LOCK), lock)):
                    (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
                    (Path(tmp) / path).write_text(json.dumps(value))
                if accepted:
                    inventory.workshop_test_tarballs(Path(tmp))
                else:
                    with self.assertRaisesRegex(ValueError, "engines"):
                        inventory.workshop_test_tarballs(Path(tmp))

    def test_ci_tlc_takes_the_pinned_tlc_and_java(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub(root / "bin/curl", '#!/bin/sh\necho "$@" > "$RUNNER_TEMP/url"\n')
            stub(root / "bin/sha256sum", "#!/bin/sh\n")
            stub(root / "java/bin/java", "#!/bin/sh\n")
            env = {"PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": tmp,
                   "GITHUB_ENV": str(root / "env"), f"JAVA_HOME_{PIN['java']}_X64": str(root / "java")}
            done = subprocess.run(["bash", "tools/ci-tlc.sh"], cwd=ROOT, env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(f"/download/v{PIN['tlc']}/", (root / "url").read_text())

    def test_lean_module_supports_the_pinned_release(self):
        code = "import('./skills/statechart/scripts/lean/ir.ts').then(m => console.log(m.SUPPORTED_LEAN))"
        found = subprocess.check_output(["node", "--disable-warning=ExperimentalWarning", "-e", code],
                                        cwd=ROOT, text=True)
        self.assertEqual(found.strip(), "v" + PIN["lean"])

    def test_stock_handoff_requires_the_pinned_go(self):
        probe = load("tools/check_stock_handoff.py")
        for go, error in ((PIN["go"], "next command"), (below(PIN["go"]), "Expected Go")):
            with self.subTest(file="tools/check_stock_handoff.py", go=go), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "archive").write_bytes(b"")
                wrapper = {"unpack": lambda *_: Path(tmp), "SHA256": "", "REV": ""}
                replies = [f"go version go{go} linux/amd64", RuntimeError("next command")]
                with patch.object(probe.runpy, "run_path", return_value=wrapper), \
                        patch.object(probe.shutil, "which", return_value="/go/bin/go"), \
                        patch.object(probe, "command", side_effect=replies), redirect_stdout(io.StringIO()), \
                        self.assertRaisesRegex(RuntimeError, error):
                    probe.build_inputs(Path(tmp) / "archive", Path(tmp), Path(tmp))


class RuntimeGuards(unittest.TestCase):
    """Each guard accepts the declared minimum and refuses the release before it."""

    def versions(self, tool):
        return (MINIMUM[tool], True), (below(MINIMUM[tool]), False)

    def test_gate_preparation(self):
        wrapper = "skills/poteto-mode/scripts/no-mistakes.py"
        gate = load(wrapper)
        for python, accepted in self.versions("python"):
            for release in (True, False):
                for cached in (True, False):
                    if accepted and not cached:
                        continue
                    with self.subTest(file=wrapper, python=python, release=release, cached=cached), \
                            tempfile.TemporaryDirectory() as tmp, \
                            patch.dict(os.environ, XDG_CACHE_HOME=tmp), \
                            patch.object(gate, "target", return_value=gate.CONTRACT["targets"]["linux-amd64"]
                                         if release else None):
                        binary = gate.release()[0] / "no-mistakes"
                        if cached:
                            stub(binary, "#!/bin/sh\n")
                        before = sorted(Path(tmp).rglob("*"))
                        with patch.object(sys, "version_info", parts(python)), \
                                patch.object(gate, "install_notices"), patch.object(gate.subprocess, "run") as run:
                            if accepted:
                                self.assertEqual(gate.install(), binary)
                            else:
                                for prebuilt in (None, Path(tmp) / "prebuilt") if release else (None,):
                                    with self.assertRaisesRegex(ValueError, f"Python {MINIMUM['python']} or later"):
                                        gate.install(prebuilt)
                                self.assertFalse(gate.build_status()["python_3_14"])
                                with self.assertRaisesRegex(ValueError, f"Python {MINIMUM['python']} or later"):
                                    gate.prepare()
                                gate.install_notices.assert_not_called()
                        run.assert_not_called()
                        self.assertEqual(sorted(Path(tmp).rglob("*")), before)

    def test_junit_reader(self):
        path = "skills/poteto-mode/scripts/watch-pr/junit-archive.py"
        main = runpy.run_path(str(ROOT / path))["main"]
        for python, accepted in self.versions("python"):
            output = io.StringIO()
            with self.subTest(file=path, python=python), redirect_stdout(output), \
                    patch.object(sys, "argv", [path, "unknown", "1"]), \
                    patch.object(sys, "version_info", parts(python)):
                main()
                self.assertEqual(f"Python {MINIMUM['python']} or newer" in output.getvalue(), not accepted)

    def test_mac_coexistence_check(self):
        path = "tools/check_mac_coexist.py"
        check = load(path)
        argv = [path, "--stock", "a", "--release", "b", "--next", "c"]
        for python, accepted in self.versions("python"):
            with self.subTest(file=path, python=python), patch.object(sys, "argv", argv), \
                    patch.object(check.platform, "system", return_value="Darwin"), \
                    patch.object(check.platform, "machine", return_value="arm64"), \
                    patch.object(check, "probe") as probe, patch.object(check.os, "umask"):
                with patch.object(sys, "version_info", parts(python)):
                    if accepted:
                        check.main()
                    else:
                        with self.assertRaisesRegex(Exception, f"Python {MINIMUM['python']} or later"):
                            check.main()
                self.assertEqual(probe.called, accepted)

    def test_gate_check_interpreter(self):
        for python, accepted in self.versions("python"):
            with self.subTest(file="tools/gate-check.sh", python=python), tempfile.TemporaryDirectory() as tmp:
                fixture = Path(tmp) / "fixture.py"
                fixture.write_text(f"import sys\nif sys.argv[1] == '-c':\n    sys.version_info = {parts(python)}\n"
                                   "    exec(sys.argv[2])\n")
                interpreter = stub(Path(tmp) / "python",
                                   f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(fixture))} "$@"\n')
                done = subprocess.run(["bash", "tools/gate-check.sh", "lint"], cwd=ROOT, capture_output=True,
                                      text=True, env={**os.environ, "PSTACK_GATE_PYTHON": str(interpreter)})
                self.assertEqual(done.returncode, 0 if accepted else 2, done.stderr)

    def test_statechart_launcher(self):
        launcher = "skills/statechart/scripts/statechart"
        for tool in ("node", "bun", "deno"):
            for version, accepted in self.versions(tool):
                with self.subTest(file=launcher, tool=tool, version=version), tempfile.TemporaryDirectory() as tmp:
                    for name in ("node", "bun", "deno"):
                        found = ".".join(map(str, parts(version if name == tool else "0.0.0")))
                        stub(Path(tmp) / name, f'#!/bin/sh\n[ "$1" = --version ] && echo v{found} || echo {name}\n')
                    done = subprocess.run([str(ROOT / launcher)], capture_output=True, text=True,
                                          env={"PATH": f"{tmp}{os.pathsep}/usr/bin{os.pathsep}/bin"})
                    self.assertEqual((done.returncode, done.stdout), (0, tool + "\n") if accepted else (127, ""))

    def test_sketch_renderer(self):
        script = "skills/pr-recap/scripts/sketch/sketch.mjs"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fresh, installed = root / "fresh", root / "installed"
            for folder in (fresh, installed):
                folder.mkdir()
                for name in ("sketch.mjs", "package.json", "bun.lock"):
                    shutil.copy((ROOT / script).with_name(name), folder)
            key = hashlib.sha256((installed / "package.json").read_bytes() + b"\0"
                                 + (installed / "bun.lock").read_bytes()).hexdigest()
            stub(installed / "node_modules/.pr-recap-sketch-install-key", key)
            override = root / "bun-version.mjs"
            env = {**os.environ, "PATH": str(root / "bin"), "TMPDIR": tmp}
            node = shutil.which("node")

            def stderr(folder, command):
                done = subprocess.run([*command, str(folder / "sketch.mjs"), "scene.json", "out.png"], cwd=root,
                                      env=env, capture_output=True, text=True)
                self.assertEqual(done.returncode, 2, done.stderr)
                return done.stderr

            def path_bun(version):
                stub(root / "bin/bun", f'#!/bin/sh\n[ "$1" = --version ] && echo {version} && exit 0\nexit 1\n')

            for bun, accepted in self.versions("bun"):
                path_bun(bun)
                override.write_text(f"Object.defineProperty(process.versions, 'bun', {{ value: '{bun}' }})")
                for folder, command in ((fresh, [node, *node_claims(node=MINIMUM["node"])]),
                                        (installed, [shutil.which("bun"), "--preload", str(override)])):
                    with self.subTest(file=script, runtime=command[0], bun=bun):
                        self.assertEqual("this is Bun" not in stderr(folder, command), accepted)
            path_bun(MINIMUM["bun"])
            for version, accepted in self.versions("node"):
                with self.subTest(file=script, node=version):
                    self.assertEqual("this is Node" not in stderr(fresh, [node, *node_claims(node=version)]), accepted)

    def test_poteto_bootstrap(self):
        path = "skills/poteto-mode/scripts/bootstrap.ts"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("bootstrap.ts", "package.json", "bun.lock"):
                shutil.copy((ROOT / path).with_name(name), root)
            stub(root / "node_modules/commander/package.json", "{}")
            key = subprocess.check_output(["bun", "-e", "const {createHash} = require('crypto'), fs = require('fs');"
                                           "console.log(createHash('sha256').update(fs.readFileSync('package.json'))"
                                           ".update('\\0').update(fs.readFileSync('bun.lock')).digest('hex'))"],
                                          cwd=root, text=True)
            (root / "node_modules/.poteto-mode-tools-install-key").write_text(key)
            for bun, accepted in self.versions("bun"):
                code = (f"Object.defineProperty(process.versions, 'bun', {{ value: '{bun}' }});"
                        "(await import('./bootstrap.ts')).ensureDependenciesInstalled()")
                with self.subTest(file=path, bun=bun):
                    done = subprocess.run(["bun", "-e", code], cwd=root, capture_output=True, text=True)
                    self.assertEqual(done.returncode == 0, accepted, done.stderr)

    def test_workshop_launcher(self):
        path = "skills/workshop/scripts/workshop.mjs"
        with tempfile.TemporaryDirectory() as tmp:
            def readiness(**claims):
                return subprocess.run([shutil.which("node"), *node_claims(**claims), str(ROOT / path), "readiness"],
                                      env={"HOME": tmp, "PATH": tmp}, capture_output=True, text=True)

            for version, accepted in self.versions("node"):
                with self.subTest(file=path, node=version):
                    done = readiness(node=version)
                    self.assertEqual(done.returncode == 0, accepted, done.stderr)
            with self.subTest(file=path, release=PIN["node-release"]):
                done = readiness(version="v" + PIN["node-release"], platform="linux", arch="x64")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(Path(json.loads(done.stdout)["cache"]).name.startswith("prebuilt-"), done.stdout)


def workflow(name):
    return json.loads(subprocess.check_output(
        ["bun", "-e", "console.log(JSON.stringify(Bun.YAML.parse(await Bun.stdin.text())))"],
        input=(ROOT / name).read_bytes(),
    ))


def commands(run):
    return {match[1] for match in
            re.finditer(r"(?:^\s*|[;&|(]\s*)(python3?|pip|node|npm|npx|bunx?|go|uv|bash tools/ci-tlc\.sh)(?=\s|$)", run)}


class Workflows(unittest.TestCase):
    NEEDS = {"python": "python", "python3": "python", "pip": "python", "node": "node", "npm": "node",
             "npx": "node", "bash tools/ci-tlc.sh": "node", "bun": "bun", "bunx": "bun", "go": "go"}

    def test_jobs_set_up_the_declared_versions_before_using_them(self):
        """Matt, 2026-12-31: CI pins Node 24.11.0, except the integration job."""
        jobs_seen = 0
        for name in tracked(".github/workflows"):
            expected = {"python": MINIMUM["python"], "bun": MINIMUM["bun"], "go": PIN["go"],
                        "node": PIN["node-release"] if name == RELEASE_WORKFLOW else MINIMUM["node"]}
            for job_name, job in workflow(name)["jobs"].items():
                jobs_seen += 1
                ready, uv = {}, []
                for step in job.get("steps", []):
                    action = re.search(r"/setup-(python|node|bun|go)@", step.get("uses", ""))
                    if action:
                        tool = action[1]
                        with self.subTest(file=name, job=job_name, setup=tool):
                            versions = {key: value for key, value in step.get("with", {}).items() if "version" in key}
                            self.assertEqual(versions, {f"{tool}-version": expected[tool]})
                        ready[tool] = step.get("if")
                    for line in step.get("run", "").splitlines():
                        for command in commands(line):
                            with self.subTest(file=name, job=job_name, command=command):
                                if command == "uv":
                                    self.assertTrue(uv and uv[0] in (None, step.get("if")), "uv is not installed first")
                                else:
                                    tool = self.NEEDS[command]
                                    self.assertIn(tool, ready)
                                    self.assertIn(ready[tool], (None, step.get("if")))
                        if line.split() == UV_INSTALL:
                            uv.append(step.get("if"))
                        for image in re.findall(r"^\s*docker pull (python:[^@\s]+)", line):
                            with self.subTest(file=name, job=job_name, image=image):
                                self.assertEqual(image, f"python:{PIN['python-image']}-slim")
                if "bun" in ready:
                    with self.subTest(file=name, job=job_name, check="Bun suites also start Node"):
                        self.assertIn("node", ready)
        self.assertGreater(jobs_seen, 0)

    def test_uv_requirement_is_the_pinned_hashed_release(self):
        lines = (ROOT / "tools/uv-requirements.txt").read_text().replace("\\\n", " ").splitlines()
        requirements = [line.split() for line in lines if line.strip() and not line.startswith("#")]
        self.assertEqual([words[0] for words in requirements], [f"uv=={PIN['uv']}"])
        self.assertTrue(all(word.startswith("--hash=sha256:") for word in requirements[0][1:]))
        self.assertGreater(len(requirements[0]), 1)


if __name__ == "__main__":
    unittest.main()
