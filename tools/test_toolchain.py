"""Every toolchain version stated in this repository matches toolchain.json."""
import json
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = json.loads((ROOT / "toolchain.json").read_text())
MINIMUM, PIN = TOOLCHAIN["minimum"], TOOLCHAIN["pin"]
STATED = re.compile(r"\b(Python|Node|npm|Bun|Deno) (?:v?(\d+(?:\.\d+)*)(?:\+| or (?:later|newer))|>= ?v?(\d+(?:\.\d+)*))")
# Recorded runs, port history, eval inputs and the retained older wrapper keep the versions they were written with.
HISTORY = re.compile(r"PORTING\.md|evals/promises/results/|evals/[^/]+/cases/|.*\.fixture$")
SETUP = re.compile(r"^ +(python|node|bun|go)-version: (.*)$", re.MULTILINE)
JOB = re.compile(r"^  [\w-]+:\n(?:(?:    .*)?\n)+", re.MULTILINE)
RELEASE_WORKFLOW = ".github/workflows/integration-build.yml"
VERSION = r"(\d+(?:\.\d+)+)"


def guard(version, width=2):
    return ", ".join((version.split(".") + ["0"])[:width])


def packed(version):
    major, minor, patch = (*version.split("."), "0")[:3]
    return str(int(major) * 1000000 + int(minor) * 1000 + int(patch))


# (file, pattern with one group, expected value). Every match must equal the expected value.
LOCATIONS = [
    ("CONTRIBUTING.md", r"CI uses Python (\S+),", MINIMUM["python"]),
    ("CONTRIBUTING.md", r"CI uses .*?Bun (\S+),", MINIMUM["bun"]),
    ("CONTRIBUTING.md", rf"CI uses .*?Node {VERSION}", MINIMUM["node"]),
    ("CONTRIBUTING.md", rf"its bundled npm {VERSION}", MINIMUM["npm"]),
    ("CONTRIBUTING.md", rf"`uv` on PATH with Python {VERSION}", MINIMUM["python"]),
    ("CONTRIBUTING.md", rf"installs/python/{VERSION}/", PIN["python-grader"]),
    ("tools/gate-check.sh", rf"--python {VERSION} python", MINIMUM["python"]),
    ("tools/gate-check.sh", rf"^pinned=.*/python/{VERSION}/", PIN["python-grader"]),
    ("evals/promises/README.md", rf"installs/python/{VERSION}", PIN["python-grader"]),
    ("tools/gate-check.sh", r"version_info < \((.*?)\)", guard(MINIMUM["python"])),
    ("evals/promises/test_account_paths.py", rf"installs/node/{VERSION}", PIN["node-grader"]),
    ("tools/check_mac_coexist.py", r"version_info >= \((.*?)\)", guard(MINIMUM["python"])),
    ("skills/poteto-mode/scripts/no-mistakes.py", r"version_info (?:<|>=) \((.*?)\)", guard(MINIMUM["python"])),
    ("skills/poteto-mode/scripts/watch-pr/junit-archive.py", r"version_info < \((.*?)\)", guard(MINIMUM["python"])),
    ("tools/integrations/inventory.py", rf'"python": ">={VERSION}"', MINIMUM["python"]),
    ("tools/integrations/inventory.py", rf'"node": ">={VERSION}"', MINIMUM["node"]),
    ("tools/skill-scan/requirements.txt", rf"--python-version {VERSION}", MINIMUM["python"]),
    ("skills/workshop/scripts/workshop.mjs", r"major < (\d+) ", MINIMUM["node"].split(".")[0]),
    ("skills/workshop/scripts/workshop.mjs", r"major === (\d+) ", MINIMUM["node"].split(".")[0]),
    ("skills/workshop/scripts/workshop.mjs", r"minor < (\d+)\)", MINIMUM["node"].split(".")[1]),
    ("skills/workshop/scripts/workshop.mjs", rf"=== 'v{VERSION}'", PIN["node-release"]),
    ("tests/workshop/prebuilt.mjs", rf"=== 'v{VERSION}'", PIN["node-release"]),
    ("skills/statechart/scripts/statechart", r'"\$node" -ge (\d+)', packed(MINIMUM["node"])),
    ("skills/statechart/scripts/statechart", r"version bun\)\" -ge (\d+)", packed(MINIMUM["bun"])),
    ("skills/statechart/scripts/statechart", r"version deno\)\" -ge (\d+)", packed(MINIMUM["deno"])),
    ("skills/pr-recap/scripts/sketch/sketch.mjs", r"MIN_BUN = \[(.*?)\]", guard(MINIMUM["bun"], 3)),
    ("skills/poteto-mode/scripts/bootstrap.ts", rf'MINIMUM_BUN = "{VERSION}"', MINIMUM["bun"]),
    ("skills/pr-recap/references/sketch.md", rf"bun@{VERSION}", MINIMUM["bun"]),
    ("skills/pr-recap/SKILL.md", rf"bun@{VERSION}", MINIMUM["bun"]),
    ("skills/poteto-mode/scripts/no-mistakes/gatekeeper.json", rf'"go": "{VERSION}"', PIN["go"]),
    ("tools/integrations/gate.py", rf'^GO = "go{VERSION}"', PIN["go"]),
    ("tools/integrations/gate.md", rf"exactly Go {VERSION}", PIN["go"]),
    ("tools/check_stock_handoff.py", rf"[Gg]o ?{VERSION}", PIN["go"]),
    ("docs/stock-handoff-probe.md", rf"Go {VERSION}", PIN["go"]),
    ("docs/integration-build.md", rf"Substitute `python{VERSION}`", MINIMUM["python"]),
    ("docs/integration-build.md", rf"Go {VERSION}", PIN["go"]),
    ("docs/integration-build.md", rf"Node {VERSION} on|Node {VERSION}, npm", PIN["node-release"]),
    ("tests/workshop/README.md", rf"Node {VERSION}", PIN["node-release"]),
    ("tools/uv-requirements.txt", rf"^uv=={VERSION}", PIN["uv"]),
    ("skills/statechart/scripts/run.ts", r"java@temurin-(\d+)", PIN["java"]),
    ("skills/statechart/scripts/run.ts", rf"\]@{VERSION}", PIN["tlc"]),
    ("skills/statechart/scripts/lean/ir.ts", rf'SUPPORTED_LEAN = "v{VERSION}"', PIN["lean"]),
    ("tools/probe-subagent-install.py", rf'"skills@{VERSION}"', PIN["skills"]),
    ("README.md", rf"skills@{VERSION}", PIN["skills"]),
    ("evals/canon/oracles/shared.py", rf"python:{VERSION}-slim", PIN["python-image"]),
    ("evals/port-value/study.py", rf"python:{VERSION}-slim", PIN["python-image"]),
    ("evals/verify-commands/oracles/check_plan.py", rf"python:{VERSION}-slim", PIN["python-image"]),
    ("evals/promises/taste/domain.py", rf"python:{VERSION}-slim", PIN["python-image"]),
    ("tools/check_stock_handoff.py", rf"python:{VERSION}-bookworm", PIN["python-image"]),
    (".github/workflows/lint.yml", rf"python:{VERSION}-slim", PIN["python-image"]),
]


def tracked(*paths):
    names = subprocess.check_output(["git", "ls-files", "-z", *paths], cwd=ROOT, text=True).split("\0")
    return [name for name in names if name]


class Toolchain(unittest.TestCase):
    def test_listed_locations_match(self):
        for name, pattern, expected in LOCATIONS:
            with self.subTest(file=name, pattern=pattern):
                found = [next(filter(None, match.groups())) for match in
                         re.finditer(pattern, (ROOT / name).read_text(), re.MULTILINE)]
                self.assertTrue(found, "No match. Update LOCATIONS when a declaration moves.")
                self.assertEqual(set(found), {expected})

    def test_stated_minimums_match(self):
        """Matt, 2026-12-31: "one number everywhere"."""
        stated = 0
        for name in tracked():
            if HISTORY.match(name) or (ROOT / name).is_symlink() or not (ROOT / name).is_file():
                continue
            try:
                text = (ROOT / name).read_text()
            except UnicodeDecodeError:
                continue
            for tool, later, bounded in STATED.findall(text):
                stated += 1
                with self.subTest(file=name, tool=tool):
                    self.assertEqual(later or bounded, MINIMUM[tool.lower()])
        self.assertGreater(stated, 0)

    def test_workflows_pin_every_runtime_they_use(self):
        for name in tracked(".github/workflows"):
            text = (ROOT / name).read_text()
            release = name == RELEASE_WORKFLOW
            for tool, value in SETUP.findall(text):
                expected = {"node": PIN["node-release"] if release else MINIMUM["node"], "go": PIN["go"]}.get(tool) or MINIMUM[tool]
                with self.subTest(file=name, tool=tool):
                    self.assertEqual(value, f'"{expected}"')
            for tool in ("python", "node", "bun", "go"):
                with self.subTest(file=name, tool=tool, check="each setup action names a version"):
                    self.assertEqual(text.count(f"/setup-{tool}@"), len(re.findall(rf"^ +{tool}-version: ", text, re.MULTILINE)))
            for job in JOB.findall(text.partition("\njobs:\n")[2]):
                if "/setup-bun@" in job:
                    with self.subTest(file=name, job=job.split(":")[0].strip(), check="Bun suites also start Node"):
                        self.assertIn("/setup-node@", job)
                for command, action in ((r"python3?|pip", "setup-python"), (r"node|npm|npx|ci-tlc\.sh", "setup-node"),
                                        (r"bunx?", "setup-bun"), (r"go", "setup-go")):
                    if re.search(rf"(?:run: |^ {{10}}|\$\(|bash tools/)(?:{command}) ", job + " ", re.MULTILINE):
                        with self.subTest(file=name, job=job.split(":")[0].strip(), action=action):
                            self.assertIn(f"/{action}@", job)
            for line in re.findall(r".*pip install .*", text):
                with self.subTest(file=name, line=line.strip()):
                    self.assertIn("--require-hashes", line)
                    self.assertIn("requirements.txt", line)


if __name__ == "__main__":
    unittest.main()
