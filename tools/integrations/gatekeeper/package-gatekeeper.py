"""Build a local PStack Gatekeeper candidate without activating it or installing skills."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

BUILD = Path(__file__).resolve().parent
RECIPE = BUILD.parent / "gate.py"
SCRIPTS = BUILD.parents[2] / "skills/poteto-mode/scripts"
LAUNCHER = Path("bin/pstack-gatekeeper")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
        epilog="Use the trusted checkout and toolchain described in tools/integrations/gate.md. "
               "Keep this package for recovery. Run OUTPUT/bin/pstack-gatekeeper --help.")
    parser.add_argument("--inputs", required=True, type=Path, help="Retained offline recipe inputs.")
    parser.add_argument("--inventory-sha256", required=True,
                        help="SHA-256 of inventory.json recorded separately at trusted collection time.")
    parser.add_argument("--output", required=True, type=Path, help="New private package directory.")
    parser.add_argument("--isolated", action="store_true", help="Build the isolated engine for disposable trials.")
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
    key = "staging" if args.isolated else adapter["runtime"]().name
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp, tempfile.TemporaryDirectory() as home:
        stage = Path(tmp)
        engine = stage / "libexec" / key
        engine.parent.mkdir()
        command = "isolated" if args.isolated else "build"
        subprocess.run([sys.executable, "-IB", RECIPE, command, "--inputs", inputs, "--output", engine],
                       check=True, stdout=subprocess.DEVNULL)
        if args.isolated:
            record = json.loads((engine / "build.json").read_bytes())
            key = record["input_sha256"][:24]
            if record["schema"] != 2 or record["inventory"] != args.inventory_sha256 or record["build"] != key:
                parser.error("Unexpected isolated build receipt.")
            engine = engine.rename(engine.parent / key)
        if (engine / "build-id").read_text() != key + "\n":
            parser.error("The offline build does not match this checkout and target.")
        metadata = subprocess.check_output(
            ["go", "version", "-m", "-json", engine / LAUNCHER.name],
            env=dict(PATH=os.environ["PATH"], HOME=home, GOENV="off", GOWORK="off", GOTOOLCHAIN="local"))
        settings = {item["Key"]: item["Value"] for item in json.loads(metadata)["Settings"]}
        host = os.uname()
        target = (host.sysname, host.machine)
        targets = runpy.run_path(str(BUILD / LAUNCHER))["TARGETS"]
        if targets.get(target) != (settings.get("GOOS"), settings.get("GOARCH")):
            parser.error("The engine target does not match a supported native system and architecture.")
        package(stage, engine, adapter["REV"], args.inventory_sha256, target)
        stage.rename(output)
    print(output / LAUNCHER)


def stage_adapter(source, destination, build):
    text = source.read_text()
    if source.name == "no-mistakes.py":
        handlers = {"managed", "git", "optional_git", "policy_at", "repository", "trial_home", "wrapper_offer"}
        nodes = ast.parse(text).body
        selected = [node for node in nodes if isinstance(node, (ast.Import, ast.ImportFrom))
                    or isinstance(node, ast.FunctionDef) and node.name in handlers
                    or isinstance(node, ast.Assign) and node.targets[0].id == "PATCH"]
        if {node.name for node in selected if isinstance(node, ast.FunctionDef)} != handlers:
            raise ValueError("Lifecycle adapter changed. Review the isolated package.")
        text = "\n\n".join(ast.get_source_segment(text, node) for node in selected) + "\n"
        text = text.replace("def repository(brief=False, *, worktrees=None):",
                            "def repository(brief=False, *, worktrees=None, inspect=False, common=None):")
        text = text.replace('common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))',
                            'common = common or Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))')
        text = text.replace('branch = optional_git("symbolic-ref", "--quiet", "--short", "HEAD")',
                            'branch = None if inspect else optional_git("symbolic-ref", "--quiet", "--short", "HEAD")')
        text = text.replace("current, trusted = policy_at(head), policy_at(cached)",
                            "current, trusted = (None, None) if inspect else (policy_at(head), policy_at(cached))")
        fallback = 'return dict(info, status="upstream", gate=str(gate), reason="Keep the existing upstream gate.")'
        trial = "        trial_home(gate)\n"
        if text.count(fallback) != 1 or text.count(trial) != 1:
            raise ValueError("Gate ownership rules changed. Review the isolated package.")
        text = text.replace(trial, f'''        if not managed().registered_trial(trial_home(gate), info, gate, worktrees, git):
            return dict(info, status="conflict", reason="Trial registration and checkout disagree.")
        binary = PATCH.parents[1] / {build!r} / "pstack-gatekeeper"
        scripts = subprocess.check_output([binary, "pstack-hook-scripts"], timeout=10).split(b"\\0")
        for name, expected in zip(("pre-receive", "post-receive"), scripts, strict=True):
            hook = gate / "hooks" / name
            effective = git("-C", gate, "rev-parse", "--path-format=absolute", "--git-path", "hooks/" + name)
            if effective != str(hook) or hook.read_bytes() != expected:
                return dict(info, status="conflict", reason="Trial hooks disagree with the package.")
''')
        text = text.replace(fallback, 'return dict(info, status="conflict", reason="Unregistered gate location.")')
        text = text.replace('os.environ.get("NM_HOME") or Path.home() / ".no-mistakes"', 'os.environ.get("NM_HOME", "")')
        text = text.replace('    if info["status"] == "upstream":\n'
                            '        return "transition" if eligible and info["upstream_cli"] else None\n', "")
    else:
        boundary = 'any(Path(p).resolve() in state.parents for p in (info["root"], info["main"]))'
        rewrite = 'if git("ls-remote", "--get-url", url) != url:'
        create = "    state.mkdir(parents=True, exist_ok=True, mode=0o700)"
        choose = '''    target = None
    if action in ("activate", "upgrade"):
        target = generation(state, secrets.token_hex(4))'''
        if any(text.count(fragment) != 1 for fragment in (boundary, rewrite, create, choose)):
            raise ValueError("Lifecycle routing changed. Review the isolated package.")
        text = text.replace(boundary, 'any(state.is_relative_to(Path(p).resolve()) for p in info["worktrees"])')
        text = text.replace(choose, "    if target:")
        text = text.replace(create, choose + '''
    if action == "activate":
        verify_activation_routes(info, git, str(gate_path(target, info["main"])))
    missing = []
    for directory in (state, *state.parents):
        if directory.exists():
            break
        missing.append(directory)
    for directory in reversed(missing):
        directory.mkdir(mode=0o700)
        staging.callback(directory.rmdir)''')
        text = text.replace(rewrite, '''if action == "activate":
                    verify_activation_routes(info, git, url)
                elif git("ls-remote", "--get-url", url) != url:''')
        text = text.replace("destination = publication(info, git)",
                            'destination = info["enrollment"]["publication"] if action == "activate" else publication(info, git)')
        stamp = '    preview["digest"] = digest(json.dumps(preview, sort_keys=True).encode())'
        if text.count(stamp) != 1:
            raise ValueError("Lifecycle approvals changed. Review the isolated package.")
        text = text.replace(stamp, '    if action == "activate":\n        preview.update(info["enrollment"])\n' + stamp)
        queries = ('git("rev-parse", "--show-toplevel") != str(folder)\n'
                   '            or git("rev-parse", "--absolute-git-dir") != str(directory)\n'
                   '            or git("rev-parse", "--path-format=absolute", "--git-common-dir") != str(common)')
        if text.count(queries) != 1:
            raise ValueError("Checkout checks changed. Review the isolated package.")
        text = text.replace(queries, 'git("rev-parse", "--show-toplevel", "--absolute-git-dir", '
                            '"--path-format=absolute", "--git-common-dir") != f"{folder}\\n{directory}\\n{common}"')
        exemption = ('        if repository(worktrees=worktrees)["status"] not in ("upstream", "trial"):\n'
                     '            raise ValueError("Managed or unresolved gate routing. Keep the package and run recover in this checkout.")')
        if text.count(exemption) != 1:
            raise ValueError("Removal rules changed. Review the isolated package.")
        text = text.replace(exemption, '        status = repository(worktrees=worktrees)["status"]\n'
                            '        raise ValueError(f"Gate routing is {status}. Keep the package and run recover in this checkout.")')
        text += '''

def verify_activation_routes(info, git, url):
    prefix = "no-mistakes\\t"
    expected = [prefix + url + " (fetch)", prefix + url + " (push)"]
    for folder in info["worktrees"]:
        routes = git("-C", folder, "-c", f"{REMOTE}={url}", "remote", "-v")
        if [row for row in routes.splitlines() if row.startswith(prefix)] != expected:
            raise ValueError("Git would rewrite the managed URL")


def private_storage(directory):
    with os.scandir(directory) as entries:
        for item in entries:
            entry = item.stat(follow_symlinks=False)
            if stat.S_ISDIR(entry.st_mode):
                if not private_storage(item.path):
                    return False
            elif not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                return False
    return True


def retained_trial(home, main):
    gate = gate_path(home, main)
    try:
        if not stat.S_ISDIR(gate.parent.lstat().st_mode):
            raise ValueError("Invalid trial repository directory.")
        gate.lstat()
    except FileNotFoundError:
        return bool(trial_registrations(home, main, gate.stem))
    return True


def trial_registrations(home, main, gate_id):
    database = home / "state.sqlite"
    try:
        entry = database.lstat()
    except FileNotFoundError:
        return []
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise ValueError("Invalid trial registration database.")
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT id, working_path, upstream_url FROM repos WHERE id = ? OR working_path = ?",
                              (gate_id, main)).fetchall()
    except sqlite3.Error as error:
        raise ValueError("Cannot read trial registrations.") from error


def registered_trial(home, info, gate, worktrees, git):
    main = info["main"]
    try:
        if not main:
            return False
        if (os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
                or git("-C", gate, "rev-parse", "--path-format=absolute", "--git-common-dir") != str(gate)
                or git("-C", gate, "rev-parse", "--path-format=absolute", "--git-path", "objects") != str(gate / "objects")):
            return False
        for name in ("objects", "refs", "logs", "reftable", "HEAD", "packed-refs"):
            path = gate / name
            try:
                entry = path.lstat()
            except FileNotFoundError:
                if name in ("objects", "refs", "HEAD"):
                    return False
                continue
            if name in ("HEAD", "packed-refs"):
                if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                    return False
            elif not stat.S_ISDIR(entry.st_mode) or not private_storage(path):
                return False
        if os.path.lexists(gate / "objects/info/alternates"):
            return False
        origin = publication(dict(info, worktrees=[*(worktrees or ()), gate]), git)["push"]
        return trial_registrations(home, main, gate.stem) == [(gate.stem, main, origin)]
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
'''
    text = text.replace("no-mistakes", "pstack-gatekeeper").replace("pstack/nm", "pstack/gatekeeper")
    text = text.replace("pstack.noMistakesOffer", "pstack.gatekeeperOffer")
    text = text.replace("pstack-nm", "pstack-gatekeeper").replace("NM_HOME", "PSTACK_GATEKEEPER_HOME")
    text = text.replace("NO_MISTAKES_", "PSTACK_GATEKEEPER_")
    destination.write_text(text)


def package(stage, engine, revision, inventory_sha256, target):
    isolated = (engine / "build.json").is_file()
    for name in ("no-mistakes.py", "no-mistakes/managed.py"):
        destination = engine.parent / name
        destination.parent.mkdir(exist_ok=True)
        if isolated:
            stage_adapter(SCRIPTS / name, destination, engine.name)
        else:
            shutil.copyfile(SCRIPTS / name, destination)
    launcher = stage / LAUNCHER
    launcher.parent.mkdir()
    source = (BUILD / LAUNCHER).read_bytes()
    files = {str(path.relative_to(stage)): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in engine.parent.rglob("*") if path.is_file()}
    receipt = dict(version="0.0.0-local", revision=revision, build=engine.name,
                   target=target, inventory_sha256=inventory_sha256,
                   launcher_sha256=hashlib.sha256(source).hexdigest(), files=files)
    if isolated:
        receipt.update(schema=2, version=json.loads((engine / "build.json").read_bytes())["version"])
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
