"""Collect and rebuild the pinned Workshop editor in disposable directories."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
WORKSHOP = ROOT / "skills/workshop/scripts/workshop"
TESTS = ROOT / "tests/workshop"
REGISTRY = "https://registry.npmjs.org"
REVISION = "952b80866d6076773667e1b2ff2abe22eb79fd97"
SOURCE_SHA256 = "b9aeffaa6c9eb3cc8b5d48d8b14d72711fcbd8f94b72d209c6ae4eb75a0d37e1"
PATCH = Path(__file__).with_name("workshop.patch")
WORKSHOP_SHA256 = "509ed2ba36c6015736c85f9e990537e1bcf6ba8e7bc5451a21a8cc461aa5fdaf"
PATCH_SHA256 = "ebbbc33d1c5477d6659b95f4c5dcc3effb5c0279ba1cc621f57b66070616453f"
LAVISH_VERSION = "0.1.100"
PNPM_VERSION = "11.1.1"
LAVISH = f"lavish-axi-{LAVISH_VERSION}.tgz"
PNPM = f"pnpm-{PNPM_VERSION}.tgz"
PNPM_INTEGRITY = "sha512-0f319zxhe2T6GlaoHDyN/g6WbjOmAQqiVrUXrne+Idk+Ba/8DeGoOw5PKdVp9otEaujwaM1yR8C7PfD7TXvfmg=="
NODE_VERSION = "v26.13.1"
RELEASE_SHA256 = "6334dd84dde5cb83bb4bf07908af0b6e76fd46b9e0d59e8f40c94059d2cef923"
REBUILT_SHA256 = "f146c40564dd04dfa214cf4d627d55a2b30d6a6456528265861a7aa5e7e518b5"
TELEMETRY = {
    "getBuildTimeUmamiHost": "https://a.kunchenguid.com",
    "getBuildTimeUmamiWebsiteID": "ec110e22-c6db-4987-947c-3de184766708",
}


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def require_sha256(path, expected):
    if sha256(path) != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")


def integrity_digest(integrity):
    algorithm, encoded = integrity.split("-", 1)
    if algorithm != "sha512":
        raise ValueError(f"Expected SHA-512 integrity: {integrity}")
    digest = base64.b64decode(encoded, validate=True)
    if len(digest) != 64:
        raise ValueError(f"Invalid SHA-512 integrity: {integrity}")
    return digest


def verify_integrity(path, integrity):
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha512").digest() != integrity_digest(integrity):
            raise ValueError(f"Integrity mismatch: {path}")


def locked_tarballs(folders):
    tarballs = {}
    for folder in folders:
        lock = json.loads((folder / "package-lock.json").read_text())
        for name, entry in lock["packages"].items():
            if name == "":
                continue
            url = urlsplit(entry["resolved"])
            if (url.scheme, url.netloc) != ("https", "registry.npmjs.org") or not url.path.endswith(".tgz"):
                raise ValueError(f"Expected a registry tarball for {name}")
            integrity = entry["integrity"]
            filename = integrity_digest(integrity).hex() + ".tgz"
            previous = tarballs.setdefault(filename, (entry["resolved"], integrity))
            if previous != (entry["resolved"], integrity):
                raise ValueError(f"Conflicting lock entries for {name}")
    return tarballs


def reference_tarball(folder):
    entry = json.loads((folder / "project/workshop/package-lock.json").read_text())["packages"]["node_modules/lavish-axi"]
    if entry["version"] != LAVISH_VERSION:
        raise ValueError("Review the source pin for the new Lavish version")
    path = folder / (integrity_digest(entry["integrity"]).hex() + ".tgz")
    verify_integrity(path, entry["integrity"])
    return path


def run(cwd, env, *args, prefix=(), capture=False):
    return subprocess.run([*prefix, *args], cwd=cwd, env=env, check=True,
                          text=True, stdout=subprocess.PIPE if capture else None).stdout


def environment(folder):
    node = Path(shutil.which("node") or "").resolve()
    if not node.is_file():
        raise ValueError("Install the pinned Node runtime")
    env = {
        "HOME": str(folder / "home"), "PATH": str(node.parent) + os.pathsep + os.defpath,
        "XDG_CACHE_HOME": str(folder / "cache"), "XDG_CONFIG_HOME": str(folder / "config"),
        "XDG_DATA_HOME": str(folder / "data"), "CI": "true",
        "NPM_CONFIG_USERCONFIG": str(folder / "user.npmrc"),
        "NPM_CONFIG_GLOBALCONFIG": str(folder / "global.npmrc"),
        "NPM_CONFIG_CACHE": str(folder / "npm-cache"), "PNPM_HOME": str(folder / "pnpm-home"),
    }
    Path(env["HOME"]).mkdir()
    return env


def toolchain(cwd, env):
    info = json.loads(run(cwd, env, "node", "-p",
                          "JSON.stringify({node:process.version,os:process.platform,arch:process.arch,abi:process.versions.modules})",
                          capture=True))
    if info["node"] != NODE_VERSION:
        raise ValueError(f"Expected Node {NODE_VERSION}, got {info['node']}")
    info["npm"] = run(cwd, env, "npm", "--version", capture=True).strip()
    return info


def offline_prefix():
    if platform.system() == "Darwin":
        return ["/usr/bin/sandbox-exec", "-p", "(version 1) (allow default) (deny network*)"]
    if platform.system() == "Linux":
        active = {p.parent.name for p in Path("/sys/class/net").glob("*/flags")
                  if int(p.read_text(), 16) & 1}
        if active == {"lo"}:
            return []
    raise ValueError("Use a network-disabled Linux container or macOS sandbox-exec")


def prove_offline(cwd, env, prefix):
    probe = """
const {lookup} = require('node:dns/promises');
const net = require('node:net');
(async () => {
  const dnsDenied = await lookup('registry.npmjs.org').then(() => false, () => true);
  const tcpDenied = await new Promise((resolve) => {
    const socket = net.connect(443, '1.1.1.1');
    socket.on('connect', () => { socket.destroy(); resolve(false); });
    socket.on('error', () => resolve(true));
    socket.setTimeout(3000, () => { socket.destroy(); resolve(true); });
  });
  console.log(JSON.stringify({dnsDenied,tcpDenied}));
  if (!dnsDenied || !tcpDenied) process.exitCode = 1;
})();
"""
    run(cwd, env, "node", "-e", probe, prefix=prefix)


def download(cwd, env, url, path):
    run(cwd, env, "curl", "--disable", "--fail", "--silent", "--show-error",
        "--location", "--proto", "=https", "--retry", "3", "--connect-timeout", "10",
        "--max-time", "180", "--output", str(path), url)


def extract(path, destination):
    destination.mkdir()
    with tarfile.open(path, "r:gz") as archive:
        archive.extractall(destination, filter="data")


def files(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"Expected directory: {root}")
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unexpected entry: {path}")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = {
                "sha256": sha256(path), "mode": stat.S_IMODE(path.stat().st_mode),
            }
    return result


def write_json(path, record):
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")


def source_inputs(folder, scratch):
    require_sha256(folder / "source.tgz", SOURCE_SHA256)
    verify_integrity(folder / PNPM, PNPM_INTEGRITY)
    extract(folder / "source.tgz", scratch / "source")
    extract(folder / PNPM, scratch / "pnpm")
    source = scratch / "source" / f"lavish-axi-{REVISION}"
    package = json.loads((source / "package.json").read_text())
    if (package["name"], package["version"], package["packageManager"]) != ("lavish-axi", LAVISH_VERSION, f"pnpm@{PNPM_VERSION}"):
        raise ValueError("Unexpected source package identity")
    return source, scratch / "pnpm/package/bin/pnpm.cjs"


def collect_reference(folder, identity):
    project = folder / "project"
    pins = json.loads(Path(__file__).with_name("rebuild_workshop_inputs.json").read_text())
    sources = {"workshop": WORKSHOP, "tests": TESTS}
    for name, source in sources.items():
        if source.is_symlink() or not source.is_dir():
            raise ValueError(f"Expected directory: {source}")
        (project / name).mkdir(parents=True)
    for relative in pins:
        name, filename = Path(relative).parts
        source = sources[name] / filename
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Expected reference file: {source}")
        shutil.copyfile(source, project / relative)
    snapshot = files(project)
    if {name: entry["sha256"] for name, entry in snapshot.items()} != pins:
        raise ValueError("Reference input SHA-256 mismatch")
    write_json(folder / "reference.json", {"toolchain": identity, "files": snapshot})
    return locked_tarballs((project / "workshop", project / "tests"))


def collect(output, scratch, env, identity):
    source_dir, ref_dir = output / "source", output / "reference"
    source_dir.mkdir()
    ref_dir.mkdir()
    download(scratch, env, f"https://codeload.github.com/kunchenguid/lavish-axi/tar.gz/{REVISION}",
             source_dir / "source.tgz")
    download(scratch, env, f"{REGISTRY}/pnpm/-/{PNPM}", source_dir / PNPM)
    source, pnpm = source_inputs(source_dir, scratch)
    download(scratch, env, f"{REGISTRY}/lavish-axi/{LAVISH_VERSION}", ref_dir / "release.json")
    release = json.loads((ref_dir / "release.json").read_text())
    if release["gitHead"] != REVISION:
        raise ValueError("npm release gitHead differs from the pinned source revision")

    tarballs = collect_reference(ref_dir, identity)

    def fetch_tarball(item):
        filename, (url, integrity) = item
        download(scratch, env, url, ref_dir / filename)
        verify_integrity(ref_dir / filename, integrity)

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(fetch_tarball, tarballs.items()))
    reference = reference_tarball(ref_dir)
    require_sha256(reference, RELEASE_SHA256)
    verify_integrity(reference, release["dist"]["integrity"])
    extract(reference, scratch / "release")
    if (scratch / "release/package/package.json").read_bytes() != (source / "package.json").read_bytes():
        raise ValueError("Published manifest differs from the pinned source")

    store = source_dir / "store"
    run(source, env, "node", str(pnpm), "fetch", "--frozen-lockfile", "--ignore-scripts", "--store-dir", str(store))
    projects = store / "v11/projects"
    if projects.exists():
        shutil.rmtree(projects)
    write_json(source_dir / "store.json", {
        "toolchain": identity, "revision": REVISION,
        "lock_sha256": sha256(source / "pnpm-lock.yaml"), "files": files(store),
    })
    print(f"Collected {len(tarballs)} verified npm tarballs.")
    print(f"Reference inventory SHA-256: {sha256(ref_dir / 'reference.json')}")
    print(f"Source store inventory SHA-256: {sha256(source_dir / 'store.json')}")


def build_target(identity):
    baseline = platform.mac_ver()[0] if identity["os"] == "darwin" else platform.freedesktop_os_release()["PRETTY_NAME"]
    return {"toolchain": identity, "host": platform.platform(), "os_baseline": baseline}


def run_workshop_tests(source, env, prefix, *args, expected):
    report = run(source, env, "node", "--test", "--test-reporter=spec", "--test-reporter-destination=stderr",
                 "--test-reporter=junit", "--test-reporter-destination=stdout", *args, prefix=prefix, capture=True)
    passed = {case.attrib["name"] for case in ElementTree.fromstring(report).iter("testcase") if len(case) == 0}
    missing = expected - passed
    if missing:
        raise ValueError("Workshop tests did not pass: " + ", ".join(sorted(missing)))


def npm_value_options(cwd, env, prefix):
    npx = shutil.which("npx", path=env["PATH"])
    if not npx:
        raise ValueError("Workshop guidance checks require npx from the pinned Node runtime")
    script = """
const load = require('node:module').createRequire(process.argv[1])
const { definitions, shorthands } = load('@npmcli/config/lib/definitions')
const options = new Set(Object.keys(definitions).filter(key =>
  ![definitions[key].type].flat().includes(Boolean)))
for (const [key, [flag, value]] of Object.entries({ ...shorthands, shell: ['--script-shell'] })) {
  if (value === undefined && options.has(flag.slice(2))) options.add(key)
}
console.log(JSON.stringify([...options]))
"""
    return set(json.loads(run(cwd, env, "node", "-e", script, str(Path(npx).resolve()),
                              prefix=prefix, capture=True)))


def check_guidance(text, value_options):
    text = re.sub(r"\\\r?\n", "", text)
    invocation = r"""(?:^|[\s"'‘“`*(\[])/lavish(?=$|[\s"'’”`*)\],;:!?]|\.(?!\w))"""
    if re.search(invocation, text) or any(marker in text for marker in (
        "SessionStart", "chat.pluginLocations", "registerCopilotPlugin",
        "lavish-axi setup", "lavish-axi export", "lavish-axi share", "npm install -g lavish-axi",
    )):
        raise ValueError("Unexpected upstream command or registration in Workshop package")
    command = re.compile(
        r"""(?:[^\\'"`\r\n;&|<>]|\\.|(?<=[\s=])(?:'[^'\r\n]*'|"(?:[^"\\\r\n]|\\.)*"))*"""
    )
    for start in re.finditer(r"""(?:\bnpx|'npx'|"npx")[ \t]+""", text):
        args = iter(shlex.split(command.match(text, start.end()).group()))
        selected = False
        for arg in args:
            if arg.startswith("-") and arg != "--":
                key, separator, value = arg.lstrip("-").partition("=")
                if key not in ("p", "package"):
                    if not separator and key in value_options:
                        next(args, None)
                    continue
                selected = True
                package = value if separator else next(args, "")
            elif selected:
                break
            else:
                package = next(args, "") if arg == "--" else arg
            target = re.sub(r"^(?:@?[^@\s]+@)?npm:", "", package)
            target = target.rstrip(".,)]’”")
            source = re.sub(r"^(?:@[^@\s/]+/)?[^@\s/:]+@", "", target)
            if re.fullmatch(r"lavish-axi(?:@[^/:]*)?", target) or re.match(
                r"(?i:https?://registry\.npmjs\.org)(?::\d+)?"
                r"/lavish-axi/-/lavish-axi-[^/?#]+\.tgz(?=$|[?#])", source
            ) or re.match(
                r"(?:github:|(?:git\+)?https?://github\.com/)?kunchenguid/lavish-axi"
                r"(?:\.git)?(?=$|#)", source, re.IGNORECASE
            ):
                raise ValueError("Unexpected upstream command in Workshop package")
            if not selected:
                break


def check_workshop(source, archive, env, prefix):
    package_headers(archive)
    extract(archive, source / "packed")
    package = source / "packed/package"
    if (package / "plugin.json").exists() or (package / "skills").exists():
        raise ValueError("Workshop package contains upstream agent registrations")
    if files(package / "dist") != files(source / "dist"):
        raise ValueError("Packed editor differs from the build")
    help_text = run(package, env, "node", "dist/cli.mjs", "--help", prefix=prefix, capture=True)
    poll_help = run(package, env, "node", "dist/cli.mjs", "poll", "--help", prefix=prefix, capture=True)
    readme = (package / "README.md").read_text()
    if "Layout issues inbox" in help_text + poll_help + readme:
        raise ValueError("Workshop guidance advertises the hidden layout inbox")
    if "PStack Workshop" not in readme or "PStack Workshop" not in help_text or "lavish-axi poll" not in help_text:
        raise ValueError("Missing Workshop guidance")
    if "Lavish Editor" in help_text + poll_help:
        raise ValueError("Unexpected upstream editor name in Workshop help")
    value_options = npm_value_options(package, env, prefix)
    for text in (readme, help_text, poll_help):
        check_guidance(text, value_options)

    def decode_escape(match: re.Match[str]):
        token = match[1]
        if token[0] in "ux":
            return chr(int(token[1:], 16))
        return {"n": "\n", "r": "\r", "t": "\t"}.get(token, token)

    for path in (package / "dist").rglob("*"):
        if path.suffix in {".mjs", ".js"}:
            script = re.sub(r"""\\([\\/'"`nrt]|x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4})""", decode_escape, path.read_text())
            check_guidance(script, value_options)
    for command in ("setup", "share", "export", "update"):
        result = subprocess.run([*prefix, "node", "dist/cli.mjs", command, "--help"], cwd=package,
                                env=env, text=True, stdout=subprocess.PIPE)
        if result.returncode != 2 or "VALIDATION_ERROR" not in result.stdout:
            raise ValueError(f"Workshop CLI did not reject {command}")
    for fixture, checks in (("artifact-sdk-bundle", "workshop-pins"), ("chrome-client-queue", "workshop-chrome")):
        upstream = source / f"test/{fixture}.test.js"
        pilot = Path(__file__).with_name(f"{checks}.js")
        (source / f"test/{checks}.test.js").write_bytes(upstream.read_bytes() + b"\n" + pilot.read_bytes())
    run_workshop_tests(source, env, prefix, "test/workshop-pins.test.js", "test/artifact-sdk.test.js", expected={
        "Workshop pin queue", "Workshop pin send", "Workshop pin Enter", "Workshop pin Shift+Enter",
        "Workshop waits for an upload and sends its receipt with the pin",
        "the packed Workshop client reads a reply across chunks",
    })
    run_workshop_tests(
        source, env, prefix, "--test-name-pattern=^Workshop chrome", "test/workshop-chrome.test.js",
        expected={
            "Workshop chrome sends only B and keeps A queued",
            "Workshop chrome replays the newest startup revision when the canvas is ready",
            "Workshop chrome retains feedback and reports invalid canvas context until retry",
            "Workshop chrome notices a listener that starts after the first check",
            "Workshop chrome clears each refresh warning only after its own recovery",
            "Workshop chrome clears a snapshot warning after an overlapping retry succeeds",
            "Workshop chrome reports only unresolved snapshot failures",
            "Workshop chrome warns when only an older snapshot request succeeds",
            "Workshop chrome credits a retry started after another refresh began",
            "Workshop chrome waits for the committed revision before acknowledging a write",
            "Workshop chrome retries a failed diagram read and ignores late revisions",
            "Workshop chrome retries diagrams without changing the accepted write receipt",
            "Workshop chrome retries diagrams without changing the refused write receipt",
        },
    )


def rebuild(folder, output, scratch, env, identity, digest, workshop=False):
    require_sha256(folder / "store.json", digest)
    inventory = json.loads((folder / "store.json").read_text())
    if inventory["revision"] != REVISION:
        raise ValueError("Unexpected pnpm store source revision")
    if inventory["toolchain"] != identity:
        raise ValueError("Restore with the collected toolchain and target")
    if files(folder / "store") != inventory["files"]:
        raise ValueError("pnpm store is incomplete or changed")
    source, pnpm = source_inputs(folder, scratch)
    require_sha256(source / "pnpm-lock.yaml", inventory["lock_sha256"])
    if (source / "dist").exists():
        raise ValueError("Source archive contains a prebuilt dist")
    store = scratch / "store"
    shutil.copytree(folder / "store", store)
    prefix = offline_prefix()
    prove_offline(scratch, env, prefix)
    if workshop:
        patch = scratch / "workshop.patch"
        shutil.copyfile(PATCH, patch)
        require_sha256(patch, PATCH_SHA256)
        run(source, env, "git", "apply", str(patch), prefix=prefix)
        cli = source / "src/cli.js"
        lines = cli.read_text().splitlines(keepends=True)
        setup = [line for line in lines if line.startswith("    setup: `Usage: lavish-axi setup hooks")]
        if len(setup) != 1:
            raise ValueError("Expected one upstream setup help entry")
        lines.remove(setup[0])
        text = "".join(lines)
        for before, after in (
            ("Lavish Editor server connection failed", "PStack Workshop server connection failed"),
            ("Check the Lavish Editor conversation for the reply", "Check the PStack Workshop conversation for the reply"),
            ("Lavish Editor poll response was interrupted", "PStack Workshop poll response was interrupted"),
            ("Run the local Lavish Editor server.", "Run the local PStack Workshop server."),
            ("By default Lavish binds to 127.0.0.1", "By default PStack Workshop binds to 127.0.0.1"),
        ):
            text = text.replace(before, after)
        cli.write_text(text)
    run(source, env, "node", str(pnpm), "install", "--offline", "--frozen-lockfile",
        "--ignore-scripts", "--store-dir", str(store), prefix=prefix)
    run(source, env, "node", "scripts/build.js", prefix=prefix)
    version = run(source, env, "node", "dist/cli.mjs", "--version", prefix=prefix, capture=True).strip()
    if version != LAVISH_VERSION:
        raise ValueError(f"Unexpected rebuilt CLI version: {version}")
    run(source, env, "npm", "pack", "--offline", "--ignore-scripts", "--pack-destination", str(output),
        "--json", prefix=prefix)
    if workshop:
        print(f"Workshop archive SHA-256: {sha256(output / LAVISH)}")
        require_sha256(output / LAVISH, WORKSHOP_SHA256)
        check_workshop(source, output / LAVISH, env, prefix)
    write_json(output / "build.json", {
        **({"patch_sha256": PATCH_SHA256} if workshop else {}),
        "revision": REVISION, **build_target(identity),
        "store_inventory_sha256": digest, "archive_sha256": sha256(output / LAVISH),
        "files": files(source / "dist"),
    })


def build_reference(folder, output, scratch, env, identity, digest):
    manifest = folder / "reference.json"
    require_sha256(manifest, digest)
    inventory = json.loads(manifest.read_text())
    if inventory["toolchain"] != identity:
        raise ValueError("Restore with the collected toolchain and target")
    project = folder / "project"
    if project.is_symlink() or {p.name for p in project.iterdir()} != {"workshop", "tests"}:
        raise ValueError(f"Unexpected reference project: {project}")
    for name in ("workshop", "tests"):
        source = project / name
        if source.is_symlink() or not source.is_dir():
            raise ValueError(f"Expected directory: {source}")
        dest = output / name
        dest.mkdir(parents=True)
        for path in source.iterdir():
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Expected reference file: {path}")
            shutil.copy(path, dest / path.name)
    if files(output) != inventory["files"]:
        raise ValueError("Reference inputs are incomplete or changed")
    projects = (output / "workshop", output / "tests")
    tarballs = locked_tarballs(projects)
    for filename, (_, integrity) in tarballs.items():
        verify_integrity(folder / filename, integrity)
    prefix = offline_prefix()
    prove_offline(scratch, env, prefix)
    filenames = list(tarballs)
    for offset in range(0, len(filenames), 20):
        batch = filenames[offset:offset + 20]
        run(scratch, env, "npm", "cache", "add", "--offline", "--ignore-scripts",
            *(str(folder / name) for name in batch), prefix=prefix)
    for dest in projects:
        run(dest, env, "npm", "ci", "--offline", "--ignore-scripts", "--no-fund", "--no-audit", prefix=prefix)
    run(output / "workshop", env, "node", "build.mjs", prefix=prefix)
    write_json(output / "editor.json", {
        **build_target(identity), "reference_inventory_sha256": digest,
        "files": files(output / "workshop/editor"),
    })


def package_headers(path):
    with tarfile.open(path, "r:gz") as archive:
        headers = []
        names = set()
        for member in archive:
            if (not member.isfile() or not member.name.startswith("package/")
                    or member.name in names or ".." in Path(member.name).parts):
                raise ValueError(f"Unexpected package member: {member.name}")
            names.add(member.name)
            headers.append({
                "name": member.name, "mode": member.mode, "uid": member.uid, "gid": member.gid,
                "uname": member.uname, "gname": member.gname, "mtime": member.mtime,
                "pax_headers": member.pax_headers,
            })
        return headers


def compare(reference, rebuilt, output):
    reference = reference_tarball(reference)
    published_headers, rebuilt_headers = package_headers(reference), package_headers(rebuilt)
    extract(reference, output / "published")
    extract(rebuilt, output / "rebuilt")
    published, candidate = output / "published/package", output / "rebuilt/package"
    expected, actual = files(published), files(candidate)
    differences = {}
    for name in sorted(expected.keys() | actual.keys()):
        if expected.get(name) == actual.get(name):
            continue
        differences[name] = {"published": expected.get(name), "rebuilt": actual.get(name)}
    name = "dist/cli.mjs"
    if name in differences and name in expected and name in actual:
        clean = (published / name).read_bytes()
        for function, value in TELEMETRY.items():
            before = f'function {function}() {{\n  return "{value}";\n}}'.encode()
            after = f'function {function}() {{\n  return "";\n}}'.encode()
            if clean.count(before) != 1:
                break
            clean = clean.replace(before, after)
        else:
            if clean == (candidate / name).read_bytes() and expected[name]["mode"] == actual[name]["mode"]:
                differences[name]["explanation"] = "Published release workflow embeds analytics defaults"
    hashes = sha256(reference), sha256(rebuilt)
    known_archives = hashes == (RELEASE_SHA256, REBUILT_SHA256)
    report = {
        "published_sha256": hashes[0], "rebuilt_sha256": hashes[1],
        "archive_comparison": ("Pinned npm release and reproducible clean build differ due to CLI analytics defaults"
                               if known_archives else "Unexpected archive digest for release or clean build"),
        "published_headers": published_headers, "rebuilt_headers": rebuilt_headers,
        "published_files": expected, "rebuilt_files": actual, "differences": differences,
    }
    write_json(output / "comparison.json", report)
    print(f"Compared {len(expected)} published and {len(actual)} rebuilt files. Differences: {len(differences)}")
    if (not known_archives or published_headers != rebuilt_headers or set(differences) != {name}
            or "explanation" not in differences[name]):
        print(json.dumps(report, indent=2), file=sys.stderr)
        raise ValueError("Unexplained package differences")


def rename_exclusive(staged, output):
    libc = ctypes.CDLL(None, use_errno=True)
    source, target = os.fsencode(staged), os.fsencode(output)
    if sys.platform == "darwin":
        RENAME_EXCL = 4
        result = libc.renamex_np(source, target, RENAME_EXCL)
    elif sys.platform == "linux":
        AT_FDCWD, RENAME_NOREPLACE = -100, 1
        result = libc.renameat2(AT_FDCWD, source, AT_FDCWD, target, RENAME_NOREPLACE)
    else:
        raise NotImplementedError("Exclusive rename requires macOS or Linux")
    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("collect", "source", "workshop", "reference", "compare"):
        mode = sub.add_parser(command)
        if command != "collect":
            mode.add_argument("inputs", type=Path)
        if command in ("source", "workshop"):
            mode.add_argument("--store-digest", required=True)
        if command == "reference":
            mode.add_argument("--reference-digest", required=True)
        if command == "compare":
            mode.add_argument("rebuilt", type=Path)
        mode.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.error("Use a fresh output directory")
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".workshop-") as tmp:
        staged = Path(tmp) / "output"
        staged.mkdir(mode=0o700 if args.command == "workshop" else 0o777)
        if args.command == "compare":
            compare(args.inputs.resolve(), args.rebuilt.resolve(), staged)
        else:
            with tempfile.TemporaryDirectory() as scratch_dir:
                scratch = Path(scratch_dir).resolve()
                env = environment(scratch)
                identity = toolchain(scratch, env)
                if args.command == "collect":
                    collect(staged, scratch, env, identity)
                elif args.command in ("source", "workshop"):
                    rebuild(args.inputs.resolve(), staged, scratch, env, identity, args.store_digest,
                            args.command == "workshop")
                else:
                    build_reference(args.inputs.resolve(), staged, scratch, env, identity, args.reference_digest)
        sys.stdout.flush()
        rename_exclusive(staged, output)


if __name__ == "__main__":
    main()
