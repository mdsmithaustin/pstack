"""Collect inputs or rebuild the patched PStack Gatekeeper engine offline."""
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
from types import SimpleNamespace

WRAPPER = Path(__file__).resolve().parents[2] / "skills/poteto-mode/scripts/no-mistakes.py"
GO = "go1.25.0"
ARCHIVE = "no-mistakes.tar.gz"


def inventory(root, gate):
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"Expected regular input: {path}")
        if path.is_file() and path != root / "inventory.json":
            files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    if files.get(ARCHIVE) != gate.SHA256:
        raise ValueError("Unexpected no-mistakes source digest")
    return dict(revision=gate.REV, go=GO, patch=hashlib.sha256(gate.PATCH.read_bytes()).hexdigest(),
                files=files)


def collect(args, gate, work, stage):
    archive = stage / ARCHIVE
    if args.archive is None:
        shutil.copyfile(gate.download(work), archive)
        os.environ["GOPROXY"] = "https://proxy.golang.org"
    else:
        shutil.copyfile(args.archive, archive)
        os.environ["GOPROXY"] = args.proxy.resolve().as_uri()
    source = gate.unpack(archive, work)
    locks = [source / "go.mod", source / "go.sum"]
    pinned = [path.read_bytes() for path in locks]
    subprocess.run(["go", "mod", "download"], cwd=source, check=True)
    if pinned != [path.read_bytes() for path in locks]:
        raise ValueError("Module download changed the pinned go.mod or go.sum")
    proxy = work / "modules/cache/download"
    shutil.copytree(proxy, stage / "proxy", ignore=shutil.ignore_patterns("*.lock", "*.ziphash"))
    record = json.dumps(inventory(stage, gate), sort_keys=True, indent=2)
    (stage / "inventory.json").write_text(record + "\n", encoding="utf-8")


def build(inputs, gate, stage):
    os.environ["GOPROXY"] = (inputs / "proxy").as_uri()
    binary = gate.prepare(inputs / ARCHIVE)
    shutil.copy2(binary, stage / "pstack-gatekeeper")
    shutil.copyfile(binary.with_name("LICENSE"), stage / "LICENSE")
    (stage / "build-id").write_text(binary.parent.name + "\n", encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    online = commands.add_parser("collect")
    online.add_argument("--archive", type=Path)
    online.add_argument("--proxy", type=Path)
    offline = commands.add_parser("build")
    offline.add_argument("--inputs", type=Path, required=True)
    for command in (online, offline):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "collect" and (args.archive is None) != (args.proxy is None):
        parser.error("Supply --archive and --proxy together")
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.error("Choose a new output directory")

    gate = SimpleNamespace(**runpy.run_path(str(WRAPPER)))
    inputs = args.inputs.resolve() if args.command == "build" else None
    if inputs is not None:
        if output.resolve().is_relative_to(inputs):
            parser.error("Keep output outside the input directory")
        expected = inventory(inputs, gate)
        if json.loads((inputs / "inventory.json").read_bytes()) != expected:
            raise ValueError("Gatekeeper input inventory mismatch")

    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        work = Path(directory)
        entries = os.environ["PATH"].split(os.pathsep)
        search_path = os.pathsep.join(str(Path(entry).absolute()) for entry in entries)
        os.environ.clear()
        os.environ.update(PATH=search_path, HOME=directory, TMPDIR=directory, XDG_CACHE_HOME=directory,
                          GOENV="off", GOWORK="off", GOTOOLCHAIN="local", CGO_ENABLED="0",
                          GOMODCACHE=str(work / "modules"), GOCACHE=str(work / "cache"),
                          GOSUMDB="off", GOVCS="*:off", GIT_CONFIG_NOSYSTEM="1")
        version, system, arch = subprocess.check_output(
            ["go", "env", "GOVERSION", "GOHOSTOS", "GOHOSTARCH"], text=True).splitlines()
        if version != GO or (system, arch) not in {("linux", "amd64"), ("darwin", "arm64")}:
            raise ValueError(f"Expected {GO} on linux/amd64 or darwin/arm64, got {version} on {system}/{arch}")
        os.environ.update(GOOS=system, GOARCH=arch)
        with tempfile.TemporaryDirectory(dir=output.parent) as staging:
            stage = Path(staging)
            if inputs is None:
                collect(args, gate, work, stage)
            else:
                build(inputs, gate, stage)
            stage.rename(output)
    print(output)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
