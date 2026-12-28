"""Build the optional integrations in isolation. Emit only a candidate diff and evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = Path("skills/poteto-mode/scripts/no-mistakes.py")
WORKSHOP = Path("skills/workshop/scripts/workshop")
SOURCES = {
    "91d52d7b96068808cfc2f49c872b81957028a3fc": "https://github.com/mdsmithaustin/pstack-builds/releases/download/"
                                                "gatekeeper-macos-arm64-f640bc52f/no-mistakes-91d52d7b.tar.gz",
}
LAVISH = {
    "0.1.100": "https://github.com/mdsmithaustin/pstack-builds/releases/download/"
               "ci-inputs-lavish-axi-0.1.100/lavish-axi-0.1.100.tgz",
}


def run(cwd, *command, **kwargs):
    return subprocess.run(command, cwd=cwd, check=True, **kwargs)


def git(cwd, *args, **kwargs):
    return run(cwd, "git", *args, stdout=subprocess.PIPE, **kwargs).stdout


def replace(path, old, new):
    content = path.read_bytes()
    if content.count(old.encode()) != 1:
        raise ValueError(f"Expected one {old!r} in {path.name}")
    path.write_bytes(content.replace(old.encode(), new.encode()))


def retained_source(wrapper, directory):
    url = SOURCES.get(wrapper["REV"])
    if not url:
        raise ValueError(f"No retained no-mistakes source for {wrapper['REV']}. Retain it before pinning.")
    archive = directory / (wrapper["REV"] + ".tar.gz")
    subprocess.run(["curl", "--disable", "-fsSL", "--max-time", "120", "-o", archive, url], check=True)
    return archive


def replay(old, new, patch):
    # Restore context and base blobs at the verified pin before attempting a three-way merge.
    git(old, "init", "-q")
    git(old, "add", "-f", ".")
    original = git(old, "write-tree").strip()
    git(old, "apply", "--index", "--unidiff-zero", patch)
    changes = git(old, "diff", "--cached", "--binary", "--full-index", original)
    if not changes or (new / ".git").exists():
        raise ValueError("Expected a nonempty patch and a fresh upstream tree")
    (old / ".git").rename(new / ".git")
    git(new, "add", "-Af", ".")
    base = git(new, "write-tree").strip()
    git(new, "apply", "--3way", "--index", "-", input=changes)
    result = git(new, "diff", "--cached", "--binary", "--no-renames", "-U0", base)
    if not result:
        raise ValueError("No local changes remain. Inspect upstream adoption.")
    return result


def gate(root, revision, digest):
    wrapper = root / WRAPPER
    original = runpy.run_path(str(wrapper))
    pin, checksum = original["REV"], original["SHA256"]
    candidate = original
    archive = None
    patch = original["PATCH"]
    if revision and revision != pin:
        old = original["unpack"](retained_source(original, root.parent), root.parent)
        replace(wrapper, pin, revision)
        replace(wrapper, checksum, digest)
        candidate = runpy.run_path(str(wrapper))
        archive = candidate["download"](root.parent)
        new = candidate["unpack"](archive, root.parent)
        patch.write_bytes(replay(old, new, patch))
    elif digest and checksum != digest:
        raise ValueError("Cannot change the digest of the pinned revision")
    else:
        archive = retained_source(original, root.parent)
    binary = candidate["prepare"](archive)
    if binary.with_name("LICENSE").read_bytes() != patch.with_name("LICENSE").read_bytes():
        raise ValueError("Review the changed no-mistakes license")
    return {"revision": candidate["REV"], "sha256": candidate["SHA256"],
            "patch_sha256": hashlib.sha256(patch.read_bytes()).hexdigest()}


def retain_lavish(lock):
    locked = json.loads(lock.read_text())["packages"]["node_modules/lavish-axi"]
    url = LAVISH.get(locked["version"])
    if not url:
        raise ValueError(f"No retained lavish-axi {locked['version']}. Retain it before pinning.")
    redirect = f'"resolved": "{locked["resolved"]}"', f'"resolved": "{url}"'
    replace(lock, *redirect)
    return redirect


def workshop(root, lavish, openui):
    folder = root / WORKSHOP
    manifest = folder / "package.json"
    deps = json.loads(manifest.read_text())["dependencies"]
    updates = []
    for package, version in (("lavish-axi", lavish), ("@openuidev/react-lang", openui)):
        old = deps[package]
        if not version or old == version:
            continue
        if package == "lavish-axi":
            replace(folder / "bridge.mjs", f"version !== '{old}'", f"version !== '{version}'")
        replace(folder / "NOTICE.txt", package + "@" + old, package + "@" + version)
        updates.append(package + "@" + version)
    if updates:
        installer = ["mise", "exec", "--", "npm"] if shutil.which("mise") else ["npm"]
        run(folder, *installer, "install", "--package-lock-only", "--save-exact", "--ignore-scripts",
            "--no-audit", "--no-fund", *updates)
    notices = (folder / "NOTICE.txt").read_text().splitlines()
    for package, version in (("lavish-axi", lavish), ("@openuidev/react-lang", openui)):
        if f"{package}@{version or deps[package]}" not in notices:
            raise ValueError(f"Update NOTICE.txt for {package} and review its license")
    tests = root / "tests/workshop"
    lock = folder / "package-lock.json"
    redirect = None
    if os.environ.get("GITHUB_ACTIONS") == "true" and lavish in ("", deps["lavish-axi"]):
        redirect = retain_lavish(lock)
    try:
        run(tests, "bash", "journeys/gate.sh")
        run(tests, "npm", "test")
    finally:
        if redirect:
            replace(lock, *reversed(redirect))
    packages = json.loads((folder / "package-lock.json").read_text())["packages"]
    selected = {}
    for name, version in (("lavish-axi", lavish), ("@openuidev/react-lang", openui)):
        entry = packages["node_modules/" + name]
        if entry["version"] != (version or deps[name]):
            raise ValueError("Unexpected package version for " + name)
        selected[name] = {key: entry[key] for key in ("version", "integrity")}
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Pull request base commit for the required installed-gate round trip.")
    parser.add_argument("--revision", default="")
    parser.add_argument("--sha256", default="")
    parser.add_argument("--lavish", default="")
    parser.add_argument("--openui", default="")
    parser.add_argument("--installed-skills", type=Path, default=ROOT / "skills",
                        help="Use the npx installation verified by the install probe.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (args.revision or args.sha256) and not (
            re.fullmatch("[0-9a-f]{40}", args.revision) and re.fullmatch("[0-9a-f]{64}", args.sha256)):
        parser.error("Supply a full no-mistakes commit and archive SHA-256 together")
    if any(v and not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) for v in (args.lavish, args.openui)):
        parser.error("Supply exact npm release versions")
    if os.environ.get("GITHUB_EVENT_NAME") in ("pull_request", "merge_group", "push") and not args.base:
        parser.error("Change builds require a base SHA")
    if args.base and args.revision:
        parser.error("Check the installed PR pin without revision overrides")
    if args.output.exists():
        parser.error("Use a fresh output directory")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "build"
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
            os.environ.pop(name, None)
        os.environ.update(PLAYWRIGHT_BROWSERS_PATH=str(root.parent / "browsers"),
                          XDG_CACHE_HOME=str(root.parent / "cache"), GIT_CONFIG_GLOBAL=os.devnull,
                          GIT_CONFIG_NOSYSTEM="1")
        for folder in (WORKSHOP.parents[1], Path("tests/workshop"), WRAPPER.parent / "figma", WRAPPER.with_suffix("")):
            source = ROOT / folder if folder.parts[0] == "tests" else args.installed_skills / folder.relative_to("skills")
            shutil.copytree(source, root / folder,
                            ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
        for file in (WRAPPER, WRAPPER.parent / "figma.mjs"):
            shutil.copyfile(args.installed_skills / file.relative_to("skills"), root / file)
        git(root, "init", "-q")
        git(root, "add", "-f", ".")
        report = {"no-mistakes": gate(root, args.revision, args.sha256)}
        if args.base:
            from check_gate_upgrade import check
            report["upgrade"] = check(ROOT, args.base, root / WRAPPER)
        report.update(workshop(root, args.lavish, args.openui))
        diff = git(root, "diff", "--binary")
        if diff and not (args.revision or args.lavish or args.openui):
            raise ValueError("Pinned build modified its inputs")
        report["lock_sha256"] = hashlib.sha256((root / WORKSHOP / "package-lock.json").read_bytes()).hexdigest()
        report["commit"] = git(ROOT, "rev-parse", "HEAD").decode().strip()
        report["diff_sha256"] = hashlib.sha256(diff).hexdigest()
        args.output.mkdir(parents=True)
        if diff:
            (args.output / "candidate.patch").write_bytes(diff)
        summary = json.dumps(report, indent=2) + "\n"
        (args.output / "verified.json").write_text(summary)
        print(summary)


if __name__ == "__main__":
    main()
