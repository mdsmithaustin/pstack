"""Exercise a verified pilot archive in a disposable Workshop consumer."""
import argparse
import base64
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit

import rebuild_workshop as pilot


def prepare(root, env, archive, tarballs):
    for name in subprocess.check_output(
        ["git", "ls-files", "-z", "skills", "tests/workshop"], cwd=pilot.ROOT, text=True
    ).split("\0"):
        if name:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(pilot.ROOT / name, root / name)
    project = root / pilot.WORKSHOP.relative_to(pilot.ROOT)
    tests = root / "tests/workshop"
    lock = json.loads((project / "package-lock.json").read_text())
    packages = lock["packages"]
    editor = packages["node_modules/lavish-axi"]
    dependencies = pilot.locked_tarballs((project, tests))
    del dependencies[pilot.integrity_digest(editor["integrity"]).hex() + ".tgz"]
    batch = []
    for name, (_, integrity) in dependencies.items():
        pilot.verify_integrity(tarballs / name, integrity)
        batch.append(str(tarballs / name))
    for offset in range(0, len(batch), 20):
        pilot.run(root, env, "npm", "cache", "add", "--offline", "--ignore-scripts", *batch[offset:offset + 20])

    manifest = json.loads((project / "package.json").read_text())
    manifest["dependencies"]["lavish-axi"] = packages[""]["dependencies"]["lavish-axi"] = archive.as_uri()
    editor["resolved"] = archive.as_uri()
    editor["integrity"] = "sha512-" + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
    pilot.write_json(project / "package.json", manifest)
    pilot.write_json(project / "package-lock.json", lock)
    bridge = project / "bridge.mjs"
    header, marker, _ = bridge.read_text().partition("export function editor(dir) {")
    if not marker:
        raise ValueError("Missing Workshop editor build function")
    bridge.write_text(header + marker + """
  for (const name of ['dist', 'package.json', 'LICENSE', 'THIRD-PARTY-NOTICES.md'])
    fs.cpSync(path.join('node_modules/lavish-axi', name), path.join(dir, 'editor', name), { recursive: true })
}
""")
    launcher = project.parent / "workshop.mjs"
    cache = Path(pilot.run(root, env, "node", str(launcher), "prepare", capture=True).strip())
    pilot.extract(archive, root / "packed")
    for name in ("cli.mjs", "client.mjs", "server.mjs"):
        pilot.require_sha256(cache / "editor/dist" / name, pilot.sha256(root / "packed/package/dist" / name))
    return launcher


def routes(root, env, launcher):
    session = root / "session"

    def launch(command, *args):
        return pilot.run(root, env, "node", str(launcher), command, str(session), *args, capture=True)

    info = json.loads(launch("open", "tests/workshop/press.json"))
    try:
        url = urlsplit(info["url"])
        if url.hostname != "127.0.0.1" or not url.path.startswith("/session/"):
            raise ValueError("Expected a loopback Workshop session")
        origin = "http://" + url.netloc

        def post(route, body, sender=origin, expected=200):
            client = HTTPConnection(url.hostname, url.port, timeout=10)
            try:
                client.request("POST", url.path.replace("/session/", "/api/") + "/" + route,
                               json.dumps(body), {"Origin": sender, "Content-Type": "application/json"})
                response = client.getresponse()
                if response.status != expected:
                    raise ValueError(f"{route} returned {response.status}, expected {expected}")
                if expected == 200:
                    return json.load(response)
            finally:
                client.close()

        presence = session / "listener.json"
        if post("listener", {}) != {"active": False}:
            raise ValueError("Unexpected listener in manual session")
        try:
            pilot.write_json(presence, {"pid": os.getpid()})
            if post("listener", {}) != {"active": True}:
                raise ValueError("Live listener was not detected")
        finally:
            presence.unlink(missing_ok=True)

        state = session / "state.json"
        before = json.loads(state.read_text())
        brief = before["brief"] + "\n\nConfirm the print deadline."
        receipt = post("brief", {"action": "save", "key": before["key"], "brief": brief, "notes": before["notes"]})
        after = json.loads(state.read_text())
        if (after["brief"] != brief or after["key"] == before["key"] or after["sequence"] <= before["sequence"]
                or receipt["sequence"] != after["sequence"]):
            raise ValueError("Brief revision was not committed")
        request = {"action": "status", "kind": "spec", "question": "Q1"}
        post("figma", request, "https://untrusted.invalid", 403)
        if post("figma", request) != {"link": None}:
            raise ValueError("Expected an unlinked Figma spec")
    finally:
        launch("close")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--tarballs", type=Path, required=True)
    parser.add_argument("--chrome", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        env = pilot.environment(root)
        env.update(TMPDIR=str(root), NPM_CONFIG_OFFLINE="true")
        (root / "home/.npmrc").write_text("offline=true\n")
        pilot.toolchain(root, env)
        archive = root / pilot.LAVISH
        shutil.copyfile(args.archive, archive)
        pilot.require_sha256(archive, args.sha256)
        pilot.package_headers(archive)
        launcher = prepare(root, env, archive, args.tarballs.resolve())
        routes(root, env, launcher)
        print("Packed Workshop listener, brief and Figma routes passed.")
        if args.chrome:
            env["CHROME"] = str(args.chrome.resolve(strict=True))
            tests = root / "tests/workshop"
            pilot.run(tests, env, "npm", "ci", "--offline", "--ignore-scripts", "--no-fund", "--no-audit")
            pilot.run(tests, env, "npm", "test")


if __name__ == "__main__":
    main()
