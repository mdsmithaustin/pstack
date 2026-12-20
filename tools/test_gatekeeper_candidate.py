import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

RECIPE = Path(__file__).resolve().parent / "integrations/gate.py"
MEDIA = os.environ.get("PSTACK_GATE_MEDIA", "")


@unittest.skipUnless(MEDIA, "Set PSTACK_GATE_MEDIA to the retained archives")
class GatekeeperCandidate(unittest.TestCase):
    def test_candidate(self):
        """E-1 "Package `pstack-gatekeeper`, its license and build record."
        E-2 "Check the binary can report its identity and branch inventory in a disposable repository."
        E-3 "Remove upstream skill installation and refresh paths from the managed build, including embedded installers."
        E-4 "Retain the existing trial guard for `--skip-user-skill`."
        E-5 "Verify setup, activation and upgrades never write to agent skill directories."
        E-6 "Rehearse activation, upgrade, empty-cache rollback, database and Git configuration restoration, deactivation and refusal to replace a stock gate."
        E-7 "Never rename a live generation in place."
        """
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        media = Path(MEDIA).resolve()
        with tarfile.open(media / "modules.tar.gz") as modules:
            modules.extractall(root / "proxy", filter="data")
        source = media / "no-mistakes.tar.gz"
        inputs = root / "inputs"
        package = root / "package"
        recipe = [sys.executable, "-IB", RECIPE]
        subprocess.run([*recipe, "collect", "--archive", source, "--proxy", root / "proxy",
                        "--output", inputs], check=True)
        result = subprocess.check_output([*recipe, "candidate", "--inputs", inputs, "--output", package], text=True)
        self.assertIn("passed legacy upgrade and rollback", result)
        record = json.loads((package / "build.json").read_bytes())
        binary = package / "pstack-gatekeeper"
        with tarfile.open(source) as archive:
            license_file = archive.extractfile("no-mistakes-" + record["revision"] + "/LICENSE")
            if license_file is None:
                self.fail("The upstream license must be a file")
            self.assertEqual((package / "LICENSE").read_bytes(), license_file.read())
        for file in (binary, package / "LICENSE"):
            self.assertEqual(record["files"][file.name], hashlib.sha256(file.read_bytes()).hexdigest())
        self.assertEqual(record["build"], record["input_sha256"][:24])
        env = dict(PATH=os.environ["PATH"], HOME=str(root), NO_MISTAKES_TELEMETRY="0")
        version = subprocess.check_output([binary, "--version"], cwd=root, env=env, text=True)
        for token in ("PStack Gatekeeper", "v0.1.0-rc.1", record["build"], record["revision"]):
            self.assertIn(token, version)
        help_text = subprocess.check_output([binary, "--help"], cwd=root, env=env, text=True)
        self.assertIn("PStack Gatekeeper", help_text)
        self.assertNotIn("skill", help_text)
        symbols = subprocess.check_output(["go", "tool", "nm", binary], text=True,
                                          env=env | {"GOTOOLCHAIN": "local"})
        self.assertNotIn("no-mistakes/internal/skill.", symbols)
        trial = root / "pstack-nm-trial"
        trial.mkdir(mode=0o700)
        env["NM_HOME"] = str(trial)
        for args, message in [(("skill", "install"), 'unknown command "skill"'),
                              (("init",), "pstack trial requires --skip-user-skill")]:
            result = subprocess.run([binary, *args], cwd=root, env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
        for agent in (".agents", ".claude"):
            self.assertFalse(os.path.lexists(root / agent / "skills"))
