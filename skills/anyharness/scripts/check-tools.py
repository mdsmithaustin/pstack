import argparse
import errno
from functools import partial
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

try:
    import tomllib
except ImportError:
    tomllib = None


CODEX_FEATURE_COMMANDS = {
    "codex": ("list",),
    "codex-enable-multi-agent-v2": ("enable", "multi_agent_v2"),
    "codex-disable-multi-agent": ("disable", "multi_agent"),
}
DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC"


def setting_status(path, parse, keys, enabled):
    if path is None:
        return "unknown"
    try:
        with open(
            path, "rb",
            opener=lambda name, flags: os.open(name, flags | getattr(os, "O_NONBLOCK", 0)),
        ) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return "unknown"
            value = parse(stream.read().decode("utf-8"))
    except FileNotFoundError:
        return "off"
    except (OSError, ValueError, RecursionError, OverflowError):
        return "unknown"
    for key in keys:
        if not isinstance(value, dict):
            return "unknown"
        if key not in value:
            return "off"
        value = value[key]
    if type(value) is not type(enabled):
        return "unknown"
    return "on" if value == enabled else "off"


def reject_json_constant(_value):
    raise ValueError("Invalid JSON constant")


def home_settings_path(relative):
    if sys.platform == "win32":
        profile = os.environ.get("USERPROFILE")
        if profile:
            return Path(profile) / relative
    elif os.environ.get("HOME") == "":
        return None
    try:
        return Path.home() / relative
    except (RuntimeError, KeyError):
        return None


def claude_status():
    flag = "CLAUDE_CODE_ENABLE_TODO_TOOLS"
    if os.environ.get(flag) == "1":
        return "on"
    paths = (
        home_settings_path(".claude/settings.json"),
        Path(".claude/settings.json"),
        Path(".claude/settings.local.json"),
    )
    parse = partial(json.loads, parse_constant=reject_json_constant)
    statuses = [setting_status(path, parse, ("env", flag), "1") for path in paths]
    if "on" in statuses:
        return "on"
    return "unknown" if "unknown" in statuses else "off"


def windows_path_directories(path):
    while path:
        if path.startswith('"'):
            directory, closing_quote, path = path[1:].partition('"')
            if not closing_quote or (path and not path.startswith(";")):
                return
            path = path[1:]
        else:
            directory, _, path = path.partition(";")
        yield directory


def project_directory():
    cwd = Path.cwd().resolve()
    return next(
        (directory for directory in (cwd, *cwd.parents) if (directory / ".git").exists()),
        cwd,
    )


def within_project(path, project):
    for ancestor in (path, *path.parents):
        try:
            if ancestor.samefile(project):
                return True
        except (FileNotFoundError, NotADirectoryError):
            continue
    return False


def outside_project(path, project):
    path = Path(path)
    if not path.is_absolute():
        return False
    try:
        for component in (*reversed(path.parents), path):
            if within_project(component.resolve(), project):
                return False
            try:
                link = os.readlink(str(component))
            except OSError as error:
                if error.errno not in (errno.EINVAL, errno.ENOENT, errno.ENOTDIR):
                    raise
                continue
            target = component.parent.resolve() / link
            trust = outside_project(target, project)
            if trust is not True:
                return trust
    except (OSError, RuntimeError, ValueError):
        return None
    return True


def executable_candidates(name, directory, pathext=None):
    if sys.platform != "win32":
        candidate = shutil.which(name, path=directory)
        if candidate:
            yield candidate
        return
    if pathext is None:
        pathext = os.environ.get("PATHEXT") or DEFAULT_PATHEXT
    suffixes = [
        suffix.rstrip(".") for suffix in pathext.split(";")
        if suffix.startswith(".") and not any(separator in suffix for separator in "/\\:")
    ]
    if name == "node":
        suffixes.append(".exe")
    for suffix in suffixes:
        candidate = os.path.join(directory, name + suffix)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            yield candidate


def npm_platform_helpers():
    try:
        identity = " ".join(os.uname())
    except (AttributeError, OSError):
        return ("cygpath", "wslpath")
    if any(platform in identity for platform in ("CYGWIN", "MINGW", "MSYS")):
        return ("cygpath",)
    if "WSL2" in identity:
        return ("wslpath",)
    return ()


def npm_launcher_lookup(launcher):
    launcher = Path(launcher)
    try:
        with launcher.open("rb") as stream:
            prefix = stream.read(4096)
    except PermissionError:
        return None, ("node",), None
    if prefix.startswith(b"#!/bin/sh"):
        sibling_names = tuple(name for name in ("node.exe", "node") if ('"$basedir/' + name + '"').encode() in prefix)
        helpers = ()
        if sibling_names and (b"basedir=$(dirname " in prefix or b"basedir=`dirname " in prefix):
            active_helpers = ("sed", "uname", *npm_platform_helpers())
            helpers = ("dirname", *(name for name, markers in (
                ("sed", (b" | sed -e ",)),
                ("uname", (b"case `uname",)),
                ("cygpath", (b"`cygpath -w ",)),
                ("wslpath", (b"`wslpath -w ", b"$(wslpath -w ")),
            ) if name in active_helpers and any(marker in prefix for marker in markers)))
        for name in sibling_names:
            sibling = launcher.parent / name
            if sibling.is_file() and os.access(sibling, os.X_OK):
                return sibling, helpers, None
        if sys.platform != "win32" and b"PROG_EXE=node.exe" in prefix and not os.access("node", os.X_OK):
            return None, ("node.exe", *helpers), None
        return None, ("node", *helpers), None
    elif (
        launcher.suffix.lower() in (".cmd", ".bat")
        and any(marker in prefix.lower() for marker in (b'"%dp0%\\node.exe"', b'"%~dp0\\node.exe"'))
    ):
        sibling = launcher.parent / "node.exe"
        if sibling.is_file():
            return sibling, (), None
        if sys.platform == "win32":
            pathext = os.environ.get("PATHEXT") or ".EXE;.COM;.BAT;.CMD"
            if b"%pathext:;.js;=;%" in prefix.lower():
                pathext = re.sub(r";\.js;", ";", pathext, flags=re.IGNORECASE)
            return None, ("node",), pathext
    return None, ("node",), None


def codex_launcher(directories, project):
    for directory, directory_trust in directories:
        if directory_trust is False:
            continue
        for candidate in executable_candidates("codex", directory):
            if directory_trust is None:
                return None, None, None, None
            trust = outside_project(candidate, project)
            if trust is None:
                return None, None, None, None
            if not trust:
                continue
            sibling, commands, node_pathext = npm_launcher_lookup(candidate)
            if sibling is not None:
                trust = outside_project(sibling, project)
                if trust is None:
                    return None, None, None, None
                if not trust:
                    continue
            return candidate, sibling, commands, node_pathext
    return None, None, None, None


def run_codex_feature_command(action, explicit_launcher):
    try:
        windows = sys.platform == "win32"
        path = os.environ.get("PATH", "")
        path_entries = windows_path_directories(path) if windows else path.split(os.pathsep)
        project = project_directory()
        directories = [
            (directory, outside_project(directory, project)) for directory in path_entries
            if Path(directory).is_absolute() and (not os.path.isdir(directory) or os.access(directory, os.X_OK))
        ]
        if explicit_launcher is None:
            codex, sibling, commands, node_pathext = codex_launcher(directories, project)
        elif Path(explicit_launcher).is_absolute() and os.path.isfile(explicit_launcher) and os.access(explicit_launcher, os.X_OK):
            codex = explicit_launcher
            sibling, commands, node_pathext = npm_launcher_lookup(codex)
        else:
            return None
        if codex is None:
            return None
        child_directories = []
        tracked_names = commands if not windows and (sibling is not None or len(commands) > 1) else ()
        resolved_commands = set()
        for directory, trust in directories:
            if trust is not True:
                continue
            candidates = (
                (name, candidate) for name in commands if name not in resolved_commands
                for candidate in executable_candidates(name, directory, node_pathext)
            )
            if node_pathext is not None:
                first_match = next(candidates, None)
                candidates = () if first_match is None else (first_match,)
            directory_commands = set()
            for name, candidate in candidates:
                if outside_project(candidate, project) is not True:
                    break
                if name in tracked_names:
                    directory_commands.add(name)
            else:
                child_directories.append(directory)
                resolved_commands.update(directory_commands)
        if windows:
            entries = [f'"{directory}"' if ";" in directory else directory for directory in child_directories]
            env = dict(os.environ, PATH=";".join(entries), NODEFAULTCURRENTDIRECTORYINEXEPATH="1")
        else:
            env = dict(os.environ, PATH=os.pathsep.join(child_directories) or os.devnull)
        env.pop("NODE_OPTIONS", None)
        return subprocess.run(
            [codex, "features", *CODEX_FEATURE_COMMANDS[action]],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=True,
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None


def codex_features(explicit_launcher):
    statuses = {"multi_agent_v2": "unknown", "multi_agent": "unknown"}
    result = run_codex_feature_command("codex", explicit_launcher)
    if result is None:
        return statuses
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] in statuses:
            statuses[fields[0]] = {"true": "on", "false": "off"}.get(fields[-1], "unknown")
    return statuses


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("claude", *CODEX_FEATURE_COMMANDS))
    parser.add_argument("--codex-launcher")
    args = parser.parse_args()
    if args.action == "claude":
        print("CLAUDE_CODE_ENABLE_TODO_TOOLS", claude_status())
    elif args.action == "codex":
        codex_home = os.environ.get("CODEX_HOME")
        config = Path(codex_home) / "config.toml" if codex_home else home_settings_path(".codex/config.toml")
        status = "unknown" if tomllib is None else setting_status(
            config, tomllib.loads, ("tools", "update_plan", "enabled"), True
        )
        print("tools.update_plan.enabled", status)
        for flag, status in codex_features(args.codex_launcher).items():
            print(flag, status)
    else:
        success = run_codex_feature_command(args.action, args.codex_launcher) is not None
        print("success" if success else "failure")
        return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
