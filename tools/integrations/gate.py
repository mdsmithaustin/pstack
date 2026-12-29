"""Collect inputs or rebuild the patched PStack Gatekeeper engine offline."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

WRAPPER = Path(__file__).resolve().parents[2] / "skills/poteto-mode/scripts/no-mistakes.py"
GO = "go1.25.0"
VERSION = "v0.1.0-rc.1"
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
    patch = gate.CONTRACT["patch"]
    if files.get(patch["name"]) != patch["sha256"]:
        raise ValueError("Unexpected Gatekeeper patch digest")
    return dict(revision=gate.REV, go=GO, patch=patch["sha256"], files=files)


def collect(args, gate, work, stage):
    archive = stage / ARCHIVE
    if args.archive is None:
        shutil.copyfile(gate.download(work), archive)
        os.environ["GOPROXY"] = "https://proxy.golang.org"
    else:
        shutil.copyfile(args.archive, archive)
        os.environ["GOPROXY"] = args.proxy.resolve().as_uri()
    patch = gate.CONTRACT["patch"]
    changes = args.patch or (args.archive.with_name(patch["name"]) if args.archive else gate.download(work, "patch"))
    (stage / patch["name"]).write_bytes(gate.verified(changes.read_bytes(), patch))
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


def package(binary, stage):
    shutil.copy2(binary, stage / "pstack-gatekeeper")
    shutil.copyfile(binary.with_name("LICENSE"), stage / "LICENSE")


def verify_cli(binary, identity, isolated=False):
    home = "PSTACK_GATEKEEPER_HOME" if isolated else "NM_HOME"
    for flag in ("--version", "-v"):
        if subprocess.check_output([binary, flag], text=True).strip() != identity:
            raise ValueError(f"Unexpected candidate identity for {flag}")
    for args in (("axi", "run", "--intent", "--help"), ("pstack-check", "{}")):
        refusal = subprocess.run([binary, *args], capture_output=True, text=True)
        if refusal.returncode != 2 or "expected a private trial or managed binary" not in refusal.stderr:
            raise ValueError(f"Expected standalone refusal for {args[0]}")
    commands: list[tuple[str, ...]] = [()]
    trial_only = {"attach", "ci-workflow", "completion", "eject", "eval", "init", "runs", "stats", "status", "sync"}
    for path in commands:
        help_text = subprocess.check_output([binary, *path, "--help"], text=True)
        usage = " ".join(("pstack-gatekeeper", *path))
        if usage not in help_text or re.search(r'(?<![."])\bno-mistakes\b|--yes', help_text):
            raise ValueError(f"Unexpected candidate help for {usage}")
        restricted = bool(path and path[0] in trial_only) or path in {
            ("daemon", "start"), ("daemon", "restart"), ("daemon", "uninstall")}
        if ("Execution is trial-only." in help_text) != restricted:
            raise ValueError(f"Incorrect execution mode for {usage}")
        if path == ("axi", "run") and not re.search(
                r"^ +--pstack-profiles +string +.*attended managed and trial runs", help_text, re.M):
            raise ValueError("Expected profile flag guidance for both attended modes")
        if path == ("axi", "run") and not all(part in help_text for part in (
                "accepted plan's arguments exactly once", "--no-publish-intent and endpoint flags",
                "Starting a new run requires --intent", "Ordinary reattachment needs no input",
                "Private trials always skip Push, PR and CI")):
            raise ValueError("Incomplete launch or reattachment guidance")
        if path == ("axi", "answer"):
            with tempfile.TemporaryDirectory() as directory:
                trial = Path(directory) / ("pstack-gatekeeper-trial" if isolated else "pstack-nm-trial")
                trial.mkdir(mode=0o700)
                trial_help = subprocess.check_output([binary, *path, "--help"], text=True,
                                                     env={**os.environ, home: str(trial)})
            for output in (help_text, trial_help):
                example = next((line for line in output.splitlines() if "axi status" in line), "")
                if not all(value in example for value in (f"readiness.environment.{home}", "readiness.binary",
                                                          f"existing trial {home}", "packaged pstack-gatekeeper")):
                    raise ValueError("Expected managed and private trial status guidance")
        for args in ((*path, "-h"), ("help", *path)):
            if subprocess.check_output([binary, *args], text=True) != help_text:
                raise ValueError(f"Inconsistent help for {usage}")
        children = help_text.partition("Available Commands:\n")[2].split("\n\n")[0]
        commands.extend((*path, name) for name in re.findall(r"^  ([\w-]+)\s", children, re.M))
    required = {("axi", "run"), ("axi", "answer"), ("axi", "sync"), ("daemon", "start"),
                ("daemon", "status"), ("init",), ("eject",), ("sync",)}
    if not required.issubset(commands):
        raise ValueError("Missing candidate subcommands")


def verify_trial_help(binary):
    """#708 and #709. Private launch and service help contradicted trial behavior."""
    for path in (("daemon",), ("daemon", "uninstall")):
        help_text = subprocess.check_output([binary, *path, "--help"], text=True)
        if "Private trials do not inspect or remove services" not in help_text or "--force" in help_text:
            raise ValueError(f"Unexpected trial service guidance for {' '.join(path)}")
    launch = subprocess.check_output([binary, "axi", "run", "--help"], text=True)
    if not all(term in launch for term in ("feature branch", "committed changes", "clean working tree",
                                           "outside the checkout")):
        raise ValueError("Incomplete private trial launch prerequisites")


def candidate(inputs, gate, work, stage, target, isolated=False):
    if not isolated:
        legacy = gate.prepare(inputs / ARCHIVE, inputs / gate.CONTRACT["patch"]["name"])
        print("Legacy TestPstack passed in all eight packages", legacy.parent.name, flush=True)
    wrapper = work / WRAPPER.name
    shutil.copyfile(WRAPPER, wrapper)
    shutil.copytree(WRAPPER.with_suffix(""), wrapper.with_suffix(""))
    recipe = Path(__file__).resolve()
    adapter = recipe.with_name("candidate-wrapper.patch")
    subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", adapter], cwd=work, check=True)
    patch = work / gate.CONTRACT["patch"]["name"]
    port = recipe.with_name("gatekeeper.patch").read_bytes()
    patch.write_bytes((inputs / patch.name).read_bytes() + port.replace(b"@VERSION@", VERSION.encode())
                      .replace(b"@REVISION@", gate.REV.encode()))
    digest = gate.managed().file_hash
    record = dict(schema=1, component="pstack-gatekeeper", version=VERSION, mode="local", target=target,
                  upstream="kunchenguid/no-mistakes", revision=gate.REV, source=gate.SHA256, go=GO,
                  inventory=digest(inputs / "inventory.json"), recipe=digest(recipe),
                  wrapper=digest(wrapper), managed=digest(wrapper.with_suffix("") / "managed.py"), patch=digest(patch))
    if isolated:
        scripts = recipe.with_name("gatekeeper")
        fixtures = recipe.parents[2] / "tests/tools/integrations/gatekeeper/fixtures.patch"
        staged = work / "gatekeeper"
        staged.mkdir()
        record["isolation"] = {}
        for source in (scripts / "isolate.py", fixtures, fixtures.with_name("policy-test.patch"),
                       scripts / "publication.patch",
                       scripts / "storage.patch", scripts / "policy.patch", scripts / "wrapper.patch"):
            record["isolation"][source.name] = digest(shutil.copyfile(source, staged / source.name))
        subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", staged / "wrapper.patch"],
                       cwd=work, check=True)
        record["wrapper"] = digest(wrapper)
        record["schema"] = 2
    key = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
    data = wrapper.with_suffix("")
    (data / "input.sha256").write_text(key, encoding="ascii")
    api = runpy.run_path(str(wrapper))
    api["CONTRACT"]["patch"]["sha256"] = record["patch"]
    binary = api["prepare"](inputs / ARCHIVE, patch)
    print("Candidate TestPstack passed in all eight packages", binary.parent.name, flush=True)
    package(binary, stage)
    verify_cli(stage / "pstack-gatekeeper", f"PStack Gatekeeper {VERSION} build {key[:24]} upstream {gate.REV}",
               isolated=isolated)
    verify_trial_help(stage / "pstack-gatekeeper")
    if isolated:
        shutil.copyfile(binary.with_name("verify.py"), stage / "verify.py")
    files = {file.name: digest(file) for file in stage.iterdir()}
    receipt = dict(record, input_sha256=key, build=binary.parent.name, files=files)
    (stage / "build.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    if isolated:
        symbols = subprocess.check_output(["go", "tool", "nm", binary], text=True)
        if "internal/skill." in symbols or "internal/ipc.PstackBuild" not in symbols:
            raise ValueError("Unexpected isolated engine symbols")
        (stage / "build-id").write_text(key[:24] + "\n")
        return
    upgrade = runpy.run_path(str(recipe.parents[1] / "check_gate_upgrade.py"))
    upgrade["round_trip"](WRAPPER, wrapper, (gate.REV, legacy.parent.name),
                          (gate.REV, binary.parent.name), package=stage)
    print("passed legacy upgrade and rollback", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    online = commands.add_parser("collect")
    online.add_argument("--archive", type=Path)
    online.add_argument("--proxy", type=Path)
    online.add_argument("--patch", type=Path, help="Local copy of the pinned Gatekeeper patch")
    offline = commands.add_parser("build", help="Rebuild the legacy managed gate")
    pilot = commands.add_parser("candidate", help="Package Gatekeeper and rehearse a legacy upgrade")
    isolated = commands.add_parser("isolated", help="Build the isolated engine for disposable trials")
    for command in (offline, pilot, isolated):
        command.add_argument("--inputs", type=Path, required=True)
    for command in (online, offline, pilot, isolated):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "collect" and (args.archive is None) != (args.proxy is None):
        parser.error("Supply --archive and --proxy together")
    output = args.output.absolute()
    if args.command == "candidate" and output.name == "pstack-nm":
        parser.error("pstack-nm is reserved for managed gates. Choose another candidate output name.")
    if args.command == "isolated" and output.name in ("pstack-nm", "pstack-gatekeeper"):
        parser.error("Choose a directory outside managed generations.")
    if output.exists() or output.is_symlink():
        parser.error("Choose a new output directory")

    gate = SimpleNamespace(**runpy.run_path(str(WRAPPER)))
    if GO != "go" + gate.CONTRACT["go"]:
        parser.error("Gatekeeper contract and offline toolchain disagree")
    inputs = args.inputs.resolve() if args.command != "collect" else None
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
                os.environ["GOPROXY"] = (inputs / "proxy").as_uri()
                if args.command in ("candidate", "isolated"):
                    candidate(inputs, gate, work, stage, f"{system}-{arch}", args.command == "isolated")
                else:
                    binary = gate.prepare(inputs / ARCHIVE, inputs / gate.CONTRACT["patch"]["name"])
                    package(binary, stage)
                    (stage / "build-id").write_text(binary.parent.name + "\n", encoding="ascii")
            stage.rename(output)
    print(output)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
