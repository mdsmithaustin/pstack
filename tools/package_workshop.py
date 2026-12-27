"""Build an offline Workshop archive for Apple silicon from collected inputs."""
import argparse
import gzip
import json
import os
from pathlib import Path
import platform
import tarfile
import tempfile

import rebuild_workshop as pilot
import trial_workshop


def prepare(root, source, digest, tarballs):
    env = pilot.environment(root)
    identity = pilot.toolchain(root, env)
    if (identity["os"], identity["arch"], platform.machine()) != ("darwin", "arm64", "arm64"):
        raise ValueError("Build the pilot on Apple silicon with native Python and Node")
    pilot.rebuild(source, root, root, env, identity, digest, workshop=True)
    env.update(TMPDIR=str(root), NPM_CONFIG_OFFLINE="true")
    (root / "home/.npmrc").write_text("offline=true\n")
    launcher = trial_workshop.prepare(root, env, root / pilot.LAVISH, tarballs)
    ready = pilot.run(root, env, "node", str(launcher), "readiness", capture=True)
    return Path(json.loads(ready)["cache"])


def package(root, runtime, output):
    def metadata(entry):
        return entry.replace(deep=False, uid=0, gid=0, uname="", gname="", mtime=0)

    guide = Path(__file__).with_name("workshop")
    with gzip.GzipFile(output, "wb", mtime=0) as stream, tarfile.open(fileobj=stream, mode="w") as archive:
        def add(source, name):
            archive.add(source, "pstack-workshop/" + name, filter=metadata)

        add(guide / "workshop.mjs", "workshop.mjs")
        add(guide / "README.md", "README.md")
        add(pilot.ROOT / "LICENSE", "LICENSE")
        add(root / "tests/workshop/press.json", "sample.json")
        add(root / "build.json", "editor-build.json")
        for file in sorted(runtime.iterdir()):
            if file.name == "build.mjs":
                continue
            if file.name in ("editor", "assets", "grilling.md", "NOTICE.txt") or file.suffix in (".mjs", ".css"):
                add(file, "runtime/" + file.name)
        for dependency in sorted((runtime / "node_modules").iterdir()):
            if dependency.name not in (".bin", ".package-lock.json", "lavish-axi", "esbuild", "@esbuild"):
                add(dependency, "runtime/node_modules/" + dependency.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--store-digest", required=True)
    parser.add_argument("--tarballs", type=Path, required=True)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as staged, tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        archive = Path(staged) / "pstack-workshop.tar.gz"
        runtime = prepare(root, args.source.resolve(), args.store_digest, args.tarballs.resolve())
        package(root, runtime, archive)
        print(f"{pilot.sha256(archive)}  {args.output}", flush=True)
        pilot.rename_exclusive(archive, args.output)


if __name__ == "__main__":
    main()
