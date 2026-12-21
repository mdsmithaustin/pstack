"""Build a local PStack Gatekeeper candidate without activating it or installing skills."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
RECIPE = SCRIPTS.parents[2] / "tools/integrations/gate.py"
LAUNCHER = Path("bin/pstack-gatekeeper")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        epilog="Use the trusted checkout and toolchain described in tools/integrations/gate.md. "
               "Keep this package for recovery. Run OUTPUT/bin/pstack-gatekeeper --help.")
    parser.add_argument("--inputs", required=True, type=Path, help="Retained offline recipe inputs.")
    parser.add_argument("--inventory-sha256", required=True,
                        help="SHA-256 of inventory.json recorded separately at trusted collection time.")
    parser.add_argument("--output", required=True, type=Path, help="New private package directory.")
    args = parser.parse_args()
    output = args.output.absolute()
    inputs = args.inputs.resolve()
    if (output.resolve() != output or output.exists() or output.is_symlink()
            or output.is_relative_to(inputs)):
        parser.error("Choose a new directory outside the inputs without symbolic links.")
    inventory = inputs / "inventory.json"
    if inventory.is_symlink() or not inventory.is_file() or inventory.stat().st_nlink != 1:
        parser.error("Expected an unlinked regular inventory.json file.")
    if hashlib.sha256(inventory.read_bytes()).hexdigest() != args.inventory_sha256:
        parser.error("Unexpected inventory digest. Check your trusted recovery media.")

    adapter = runpy.run_path(str(SCRIPTS / "no-mistakes.py"))
    key = adapter["runtime"]().name
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp, tempfile.TemporaryDirectory() as home:
        stage = Path(tmp)
        engine = stage / "libexec" / key
        engine.parent.mkdir()
        subprocess.run([sys.executable, "-IB", RECIPE, "build", "--inputs", inputs, "--output", engine],
                       check=True, stdout=subprocess.DEVNULL)
        if (engine / "build-id").read_text() != key + "\n":
            parser.error("The offline build does not match this checkout and target.")
        metadata = subprocess.check_output(
            ["go", "version", "-m", "-json", engine / LAUNCHER.name],
            env=dict(PATH=os.environ["PATH"], HOME=home, GOENV="off", GOWORK="off", GOTOOLCHAIN="local"))
        settings = {item["Key"]: item["Value"] for item in json.loads(metadata)["Settings"]}
        host = os.uname()
        target = (host.sysname, host.machine)
        targets = runpy.run_path(str(SCRIPTS / LAUNCHER))["TARGETS"]
        if targets.get(target) != (settings.get("GOOS"), settings.get("GOARCH")):
            parser.error("The engine target does not match a supported native system and architecture.")
        package(stage, engine, adapter["REV"], args.inventory_sha256, target)
        stage.rename(output)
    print(output / LAUNCHER)


def package(stage, engine, revision, inventory_sha256, target):
    for name in ("no-mistakes.py", "no-mistakes/managed.py"):
        destination = engine.parent / name
        destination.parent.mkdir(exist_ok=True)
        shutil.copyfile(SCRIPTS / name, destination)
    launcher = stage / LAUNCHER
    launcher.parent.mkdir()
    source = (SCRIPTS / LAUNCHER).read_bytes()
    files = {str(path.relative_to(stage)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in engine.parent.rglob("*") if path.is_file()}
    receipt = dict(version="0.0.0-local", revision=revision, build=engine.name,
                   target=target, inventory_sha256=inventory_sha256,
                   launcher_sha256=hashlib.sha256(source).hexdigest(), files=files)
    data = json.dumps(receipt, indent=2, sort_keys=True).encode() + b"\n"
    (stage / "receipt.json").write_bytes(data)
    pin = hashlib.sha256(data).hexdigest().encode()
    launcher.write_bytes(source.replace(b"@receipt-sha256@", pin, 1))
    launcher.chmod(0o700)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
