import os
import re
import subprocess
import tomllib

from check_external_pins import ROOT, skill_ci

CONFIG = ROOT / ".skill-ci.toml"


def release(tag):
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    if not match:
        raise ValueError(f"Not a stable skill-ci release: {tag!r}")
    return tuple(map(int, match.groups()))


def bump(text, settings, latest):
    current = settings["version"]
    if release(latest) <= release(current):
        return None
    updated, count = re.subn(r'(?m)^(version\s*=\s*")' + re.escape(current) + '"', rf'\g<1>{latest}"', text)
    if count != 1 or tomllib.loads(updated) != settings | {"version": latest}:
        raise ValueError("Expected one version line in .skill-ci.toml")
    return updated


def main(config=CONFIG):
    try:
        text = config.read_bytes().decode()
        settings = tomllib.loads(text)
        current = settings["version"]
        latest = skill_ci()
        updated = bump(text, settings, latest)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError) as error:
        print(f"::error::skill-ci update failed: {error}")
        return 1
    if updated is None:
        print(f"skill-ci stays at {current}. The newest stable tag is {latest}.")
        return 0
    config.write_bytes(updated.encode())
    print(f"skill-ci {current} -> {latest}")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            print(f"previous={current}\nversion={latest}", file=stream)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
