"""Private, versioned no-mistakes registrations. Git's local remote selects the active version."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile

# Review custody rules against each new upstream schema before permitting a switch.
CUSTODY_SCHEMAS = {
    "a409f1eb5702f7a714c64d5e323349fdfbc24fd7": "af3183f367596a014b33bcb9cfd8e856fcb8bcdeb7915b8f36b80fd002957f5e",
    "91d52d7b96068808cfc2f49c872b81957028a3fc": "af3183f367596a014b33bcb9cfd8e856fcb8bcdeb7915b8f36b80fd002957f5e",
}
REMOTE = "remote.no-mistakes.url"
CONFIG = "intent:\n  publish_intent: false\ntest:\n  evidence:\n    store_in_repo: false\n    attach_media: false\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular file: " + path.name)
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def state_root():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not base.is_absolute():
        raise ValueError("Expected an absolute state path")
    return base.resolve() / "pstack/nm"


def verify_configs(paths):
    for config in paths:
        try:
            entry = config.lstat()
        except FileNotFoundError:
            if config.name == "config.worktree":
                continue
            raise
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or not os.access(config, os.R_OK):
            raise ValueError("Cannot verify Git configuration.")


def verify_worktree(git, folder):
    marker = folder / ".git"
    if marker.is_symlink():
        raise ValueError("Cannot verify a linked Git marker.")
    directory = Path(git("rev-parse", "--resolve-git-dir", marker))
    common = directory
    pointer = directory / "commondir"
    if os.path.lexists(pointer):
        if directory == marker:
            raise ValueError("Unexpected shared Git directory redirect.")
        common = directory.parent.parent
        backlink = directory / "gitdir"
        if (directory.parent != common / "worktrees" or not marker.is_file()
                or pointer.is_symlink() or not pointer.is_file() or pointer.stat().st_size > 16384
                or (directory / pointer.read_bytes().removesuffix(b"\n").decode()).resolve(strict=True) != common
                or backlink.is_symlink() or not backlink.is_file() or backlink.stat().st_size > 16384
                or (directory / backlink.read_bytes().removesuffix(b"\n").decode()).resolve(strict=True) != marker):
            raise ValueError("Cannot verify linked worktree paths.")
    elif directory != marker and (not marker.is_file() or os.path.lexists(directory / "gitdir")):
        raise ValueError("Cannot verify standalone Git directory.")
    if directory.resolve(strict=True) != directory or common.resolve(strict=True) != common:
        raise ValueError("Cannot verify Git directory paths.")
    verify_configs({common / "config", common / "config.worktree", directory / "config.worktree"})
    identity = git("rev-parse", "--show-toplevel", "--absolute-git-dir", "--path-format=absolute", "--git-common-dir")
    if identity != f"{folder}\n{directory}\n{common}":
        raise ValueError("Cannot verify the nearest checkout. Keep the package and check Git metadata.")
    return directory, common


def gate_urls(git, folder, *options):
    return tuple(git("-C", folder, *options, "remote", "get-url", *flags, "--all", "no-mistakes")
                 for flags in ((), ("--push",)))


def gate_routing(git, optional_git, folder):
    settings = optional_git("-C", folder, "config", "--null", "--get-regexp", r"^remote\.no-mistakes\.")
    if settings is None:
        return None
    return settings, gate_urls(git, folder)


def verify_checkout(git):
    redirects = {"GIT_CONFIG", "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_CEILING_DIRECTORIES"}
    if redirects.intersection(os.environ):
        raise ValueError("Cannot verify checkout routing. Clear Git configuration and checkout overrides before retrying.")
    cwd = Path.cwd()
    for folder in (cwd, *cwd.parents):
        marker = folder / ".git"
        try:
            marker.lstat()
        except FileNotFoundError:
            continue
        directory, common = verify_worktree(git, folder)
        rows = git("worktree", "list", "--porcelain", "-z")
        admin = common.parent if common.name == ".git" else common
        rows = rows.removeprefix(f"worktree {admin}\0bare\0\0")
        worktrees = [row.removeprefix("worktree ") for row in rows.split("\0") if row.startswith("worktree ")]
        if worktrees and worktrees[0] == str(admin) and directory == common:
            worktrees[0] = str(folder)
        elif worktrees and worktrees[0] == str(common):
            try:
                worktrees[0] = git("-C", common, "rev-parse", "--show-toplevel")
            except subprocess.CalledProcessError as error:
                raise ValueError("Cannot identify the main checkout from the separate Git directory. "
                                 "Retry from the main checkout or verify core.worktree.") from error
        if worktrees.count(str(folder)) != 1:
            raise ValueError("Cannot verify this checkout in the registered worktrees.")
        return folder, worktrees, common
    return None, [], None


def routes_agree(git, optional_git, folder, worktrees, common):
    def verified_route(sibling):
        _, sibling_common = verify_worktree(partial(git, "-C", sibling), sibling)
        if sibling_common != common:
            raise ValueError("Cannot verify a registered worktree.")
        return gate_routing(git, optional_git, sibling)

    siblings = (path for path in map(Path, worktrees) if path != folder)
    with ThreadPoolExecutor(max_workers=6) as pool:
        routes = pool.map(verified_route, siblings)
        routing = gate_routing(git, optional_git, folder)
        return all(route == routing for route in routes)


def check_removal(git, optional_git, repository):
    root = state_root()
    if root.resolve() != root or "SANDBOX_NAME" in os.environ or "NO_MISTAKES_GATE" in os.environ:
        raise ValueError("Cannot verify registrations. Keep the package and check on the host.")
    try:
        root.stat()
    except FileNotFoundError:
        pass
    else:
        for state in root.iterdir():
            private(state)
            if (state / "registered").exists():
                raise ValueError("Active registration. Keep the package and run recover in the managed checkout.")
            if any(state.iterdir()):
                raise ValueError("Retained generations. Verify each checkout before removing the package.")
    folder, worktrees, common = verify_checkout(git)
    if folder and not routes_agree(git, optional_git, folder, worktrees, common):
        raise ValueError("Gate routing differs across worktrees. Leave the registration unchanged.")
    if optional_git("config", "--name-only", "--get-regexp", r"^remote\.no-mistakes\.") is not None:
        if repository()["status"] not in ("upstream", "trial"):
            raise ValueError("Managed or unresolved gate routing. Keep the package and run recover in this checkout.")
    return dict(status="empty", reason="No registrations here. Check all other state directories before removal.")


def location(info):
    if not info["main"]:
        raise ValueError("Expected an absolute state path and a standard main checkout")
    common = Path(info["main"]).resolve() / ".git"
    return state_root() / digest(os.fsencode(common))[:16]


def generation(state, name):
    if not isinstance(name, str) or not re.fullmatch("[a-z0-9_]{8}", name):
        raise ValueError("Invalid managed generation")
    return state / name / "pstack-nm"


def gate_path(home, main):
    return home / "repos" / (digest(os.fsencode(main))[:12] + ".git")


def registered(marker):
    try:
        entry = marker.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise ValueError("Invalid managed registration marker. Stop publication and check the registration.")
    return True


def same_path(path, expected):
    if path == expected:
        return True
    try:
        return os.path.samestat(path.lstat(), expected.lstat())
    except (FileNotFoundError, NotADirectoryError):
        return False


def named(path, name):
    return same_path(path, path.parent / name)


def trial_conflict(worktrees, value, *, legacy_name=None):
    if not value:
        return False
    home = Path(value)
    try:
        resolved = home.resolve()
        if legacy_name and not named(home, legacy_name) and not named(resolved, legacy_name):
            return False
        return resolved != home or any(retained_trial(home, folder) for folder in worktrees)
    except (OSError, ValueError):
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
            checkout = Path(main)
            matches = []
            for row in db.execute("SELECT id, working_path, upstream_url FROM repos"):
                if row[0] == gate_id or row[1] == main:
                    matches.append(row)
                elif not isinstance(row[1], str) or not Path(row[1]).is_absolute():
                    raise ValueError("Invalid trial working path.")
                elif same_path(Path(row[1]).resolve(), checkout):
                    matches.append(row)
            return matches
    except sqlite3.Error as error:
        raise ValueError("Cannot read trial registrations.") from error


def private(path):
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError("Expected a private, operator-owned directory: " + str(path))


def publication(info, git):
    literal = git("config", "--null", "--get-all", "remote.origin.url").removesuffix("\0")
    if (not literal or literal.startswith("-") or re.search(r"[\x00-\x1f?#]", literal)
            or "@" in re.sub(r"^(?:ssh://)?git@", "", literal)):
        raise ValueError("Expected one credential-free origin")
    roots = {info["root"], info["main"], *info.get("worktrees", ())} - {None}
    with ThreadPoolExecutor(max_workers=6) as pool:
        checks = []
        for root in roots:
            raw = pool.submit(git, "-C", root, "config", "--null", "--get-all", "remote.origin.url")
            checks.append((raw, literal + "\0"))
            for flags in ((), ("--push",)):
                checks.append((pool.submit(git, "-C", root, "remote", "get-url", *flags, "--all", "origin"), literal))
        if any(check.result() != expected for check, expected in checks):
            raise ValueError("Expected matching origin fetch and push URLs across worktrees")
    return dict(push=literal, pr=literal)


def verify_activation_routes(info, git, url, key=REMOTE):
    prefix = key.removeprefix("remote.").removesuffix(".url") + "\t"
    expected = [prefix + url + " (fetch)", prefix + url + " (push)"]
    for folder in info["worktrees"]:
        routes = git("-C", folder, "-c", f"{key}={url}", "remote", "-v")
        if [row for row in routes.splitlines() if row.startswith(prefix)] != expected:
            raise ValueError("Git would rewrite the managed URL")


def verify_replacement_routes(info, git, url):
    expected = info["gate"] + "\n" + url
    for folder in info["worktrees"]:
        if gate_urls(git, folder, "-c", f"{REMOTE}={url}") != (expected, expected):
            raise ValueError("Git would rewrite the managed URL. Leave the registration unchanged.")


def remote_config(git, info, target):
    expected = REMOTE + " " + str(target) if target else ""
    for root in {info["root"], info["main"]}:
        for scope in ((), ("--file", str(Path(info["main"]) / ".git/config"))):
            try:
                keys = git("-C", root, "config", *scope, "--get-regexp", r"^remote\.no-mistakes\.")
            except subprocess.CalledProcessError as error:
                if error.returncode != 1:
                    raise
                keys = ""
            if keys != expected:
                raise ValueError("Foreign, additional or inherited gate settings. Leave this checkout unchanged.")


def verify_files(home, main):
    gate = gate_path(home, main)
    checks = ("build", "config.yaml", "no-mistakes", "LICENSE", "repos/" + gate.name + "/hooks/pre-receive",
              "repos/" + gate.name + "/hooks/post-receive")
    if not (gate / "objects").is_dir() or not (gate / "HEAD").is_file():
        raise ValueError("Incomplete managed bare repository")
    for name in checks:
        path = home / name
        if (path.resolve() != path or path.stat().st_nlink != 1
                or name.endswith(("receive", "no-mistakes")) and not os.access(path, os.X_OK)):
            raise ValueError("Linked or unusable managed file: " + name)
    return {name: file_hash(home / name) for name in checks}


def verify(info, home, git):
    state = location(info)
    if home != generation(state, home.parent.name) or home.resolve() != home:
        raise ValueError("Gate belongs to another checkout or state directory")
    for path in (state, home.parent, home):
        private(path)
    record = home.parent / "manifest.json"
    if record.is_symlink() or not record.is_file() or record.stat().st_nlink != 1 or record.stat().st_size > 16384:
        raise ValueError("Missing or invalid generation manifest")
    manifest = json.loads(record.read_text())
    files = verify_files(home, info["main"])
    gate = gate_path(home, info["main"])
    if "worktrees" in info:
        if os.path.lexists(gate / "commondir"):
            raise ValueError("Unexpected managed gate directory redirect.")
        verify_configs((gate / "config", gate / "config.worktree"))
    bare = "--git-dir=" + str(gate)
    with ThreadPoolExecutor(max_workers=6) as pool:
        destination = pool.submit(publication, info, git)
        hooks = pool.submit(git, bare, "config", "--get", "core.hooksPath")
        advertise = pool.submit(git, bare, "config", "--bool", "--get", "receive.advertisePushOptions")
        repository = pool.submit(git, bare, "rev-parse", "--is-bare-repository")
        urls = [pool.submit(git, bare, "remote", "get-url", *flags, "--all", "origin") for flags in ((), ("--push",))]
        target = destination.result()
    if (not isinstance(manifest, dict) or manifest.get("schema") != 1 or manifest.get("main") != info["main"]
            or manifest.get("origin") != digest(target["push"].encode()) or manifest.get("generation") != home.parent.name
            or manifest.get("files") != files
            or manifest.get("build") != (home / "build").read_text()):
        raise ValueError("Managed registration, origin or installed files changed")
    if (hooks.result() != str(gate / "hooks") or advertise.result() != "true" or repository.result() != "true"
            or any(digest(url.result().encode()) != manifest["origin"] for url in urls)):
        raise ValueError("Unexpected managed gate settings or push destination")
    db = home / "state.sqlite"
    if db.is_symlink() or not db.is_file() or db.stat().st_nlink != 1:
        raise ValueError("Missing managed database")
    return dict(manifest, publication=target)


def identify(info, gate, git):
    home = gate.parent.parent
    try:
        if not info["main"] or gate != gate_path(home, info["main"]):
            raise ValueError("Managed gate path does not match the main checkout")
        remote_config(git, info, gate)
        record = verify(info, home, git)
        return dict(info, status="managed", gate=str(gate), binary=str(home / "no-mistakes"),
                    publication=record["publication"],
                    environment={"NM_HOME": str(home)}, build=record["build"], generation=record["generation"],
                    previous=record["previous"], pilot_manifest=record.get("pilot_manifest"),
                    revision=record["revision"], reason="Use the pinned pstack gate.")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        return dict(info, status="conflict", reason="Check the managed registration: " + str(error))


@contextmanager
def idle(home, info):
    import fcntl
    lock = home / "daemon.lock"
    if lock.is_symlink() or not lock.is_file() or lock.stat().st_nlink != 1:
        raise ValueError("Invalid daemon lock")
    with lock.open("rb") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("The managed daemon is running. Finish its work and stop it before switching.") from None
        check_idle(home, info, stream)
        yield stream


def check_idle(home, info, stream):
    if not os.path.samestat(os.fstat(stream.fileno()), (home / "daemon.lock").lstat()):
        raise ValueError("Managed daemon lock changed during staging")
    for name in ("socket", "daemon.pid", "held-pushes.jsonl", "state.sqlite-wal", "state.sqlite-journal"):
        path = home / name
        if path.is_symlink() or (path.exists() and (name in ("socket", "daemon.pid") or path.stat().st_size)):
            raise ValueError("Check pending gate state before switching: " + name)
    try:
        uri = (home / "state.sqlite").as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            revision = json.loads((home.parent / "manifest.json").read_text())["revision"]
            tables = db.execute("SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            if digest(json.dumps(tables).encode()) != CUSTODY_SCHEMAS.get(revision):
                raise ValueError("Unrecognized gate database schema. Verify custody rules before switching.")
            rows = db.execute("SELECT id, working_path, upstream_url FROM repos").fetchall()
            if (len(rows) != 1 or rows[0][:2] != (gate_path(home, info["main"]).stem, info["main"])
                    or digest(rows[0][2].encode()) != info["origin_hash"]):
                raise ValueError("Database registration does not match this checkout")
            # Match branchsync.unpublishedPipelineHead as well as active monitors and pushes.
            pending = db.execute("""SELECT id, branch FROM runs WHERE status IS NULL OR push_active IS NULL OR status NOT IN
                ('completed','failed','cancelled','checks_passed','handed_off')
                OR push_active != 0 OR (custody_returned_at IS NULL AND submitted_head_sha IS NOT NULL AND
                    (head_sha != COALESCE(last_pushed_sha, submitted_head_sha)
                     OR (last_pushed_sha IS NULL AND terminal_head_verified_at IS NULL))) LIMIT 1""").fetchone()
            if pending:
                raise ValueError(f"Resolve custody for run {pending[0]!r} on {pending[1]!r} before switching.")
    except sqlite3.Error as error:
        raise ValueError("Cannot verify managed gate state") from error


def hook_command(path):
    return b"'" + os.fsencode(path).replace(b"'", b"'\"'\"'") + b"'"


def stage(home, info, binary, preview):
    home.mkdir(mode=0o700)
    exe = home / "no-mistakes"
    shutil.copyfile(binary, exe)
    exe.chmod(0o700)
    if file_hash(exe) != preview["binary_sha256"]:
        raise ValueError("Prepared build changed during staging")
    shutil.copyfile(binary.with_name("LICENSE"), home / "LICENSE")
    if file_hash(home / "LICENSE") != preview["license_sha256"]:
        raise ValueError("Prepared license changed during staging")
    (home / "build").write_text(preview["build"])
    (home / "config.yaml").write_text(CONFIG)
    (home / "daemon.lock").touch(mode=0o600)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(NM_HOME=str(home), GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_TEMPLATE_DIR="",
               NO_MISTAKES_TELEMETRY="0")
    command = [exe, "pstack-stage", preview["branch"]]
    expected = {exe.name: preview["binary_sha256"], "LICENSE": preview["license_sha256"],
                "config.yaml": preview["config_policy"], "build": digest(preview["build"].encode())}
    if info.get("from_pilot"):
        scripts = subprocess.check_output([binary, "pstack-hook-scripts"], timeout=10).split(b"\0")
        hooks = gate_path(home, info["main"]).relative_to(home) / "hooks"
        package_command, staged_command = hook_command(binary), hook_command(exe)
        for name, script in zip(("pre-receive", "post-receive"), scripts, strict=True):
            if script.count(package_command) != 1:
                raise ValueError("Expected one package executable in the " + name + " hook")
            expected[str(hooks / name)] = digest(script.replace(package_command, staged_command))
        command.extend((info["generation"], preview["current_manifest"]))
    subprocess.run(command, env=env, cwd=info["main"], timeout=45, check=True)
    files = verify_files(home, info["main"])
    if info.get("from_pilot") and files.keys() != expected.keys():
        raise ValueError("Unexpected staged receipt files")
    for name, approved in expected.items():
        if files[name] != approved:
            raise ValueError("Staged file differs from the approved preview: " + name)
    record = dict(schema=1, main=info["main"], generation=home.parent.name, previous=info.get("generation"),
                  build=preview["build"], revision=preview["revision"], origin=info["origin_hash"],
                  files=files)
    if info.get("from_pilot"):
        record["pilot_manifest"] = preview["current_manifest"]
        (home.parent / "registered").touch(exist_ok=False)
    receipt = json.dumps(record, sort_keys=True).encode()
    (home.parent / "manifest.json").write_bytes(receipt)
    return digest(receipt)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_generation(folder):
    # Persist the full new gate before the Git remote can reference it.
    for path in folder.iterdir():
        if path.is_symlink():
            raise ValueError("Unexpected link in staged gate")
        if path.is_dir():
            sync_generation(path)
        else:
            with path.open("rb") as stream:
                os.fsync(stream.fileno())
    sync_directory(folder)


def verify_gate_origin(git, gate, publication):
    if git("-C", gate, "config", "--null", "--get-all", "remote.origin.url") != publication["push"] + "\0":
        raise ValueError("Gate origin differs from the checkout.")


def switch_remote(git, config, source, destination, url):
    git("config", "--file", str(config), "--rename-section", source.removesuffix(".url"), destination.removesuffix(".url"))
    git("config", "--file", str(config), destination, url)


def check_includes(git, worktrees):
    for folder in worktrees:
        keys = git("-C", folder, "config", "--null", "--name-only", "--list")
        if any(key.startswith("includeif.hasconfig:") for key in keys.split("\0")):
            raise ValueError("A conditional Git include may change routing. Leave the registration unchanged.")


def proposal(action, info, git, binary, revision, staged=None):
    if os.name != "posix" or "SANDBOX_NAME" in os.environ or "NO_MISTAKES_GATE" in os.environ:
        raise ValueError("Run lifecycle operations from the host's POSIX checkout")
    status = info["status"]
    if status not in ("off", "required", "managed"):
        raise ValueError("Leave the existing installation unchanged: " + info["reason"])
    check_includes(git, info["worktrees"])
    if not info["origin"] or not info["branch"] or not info["head"] or not info["main"]:
        raise ValueError("Expected a main checkout, origin and a branch with a commit")
    state = location(info)
    if state.resolve() != state or any(same_path(parent, Path(root)) for root in info["worktrees"]
                                      for parent in (state, *state.parents)):
        raise ValueError("Keep managed state outside the checkout and off linked paths")
    if len(os.fsencode(state / "00000000/pstack-nm/socket")) >= (104 if os.uname().sysname == "Darwin" else 108):
        raise ValueError("State path exceeds the Unix socket limit. Choose a shorter absolute XDG_STATE_HOME.")
    config = Path(info["main"]) / ".git/config"
    pilot = info.get("pilot")
    if pilot:
        if bool(info.get("from_pilot")) != (action == "upgrade"):
            raise ValueError("Review the active installation before changing the registration.")
        destination = info["publication"]
        if not Path(destination["push"]).is_absolute():
            raise ValueError("Expected an absolute local pilot origin.")
    else:
        remote_config(git, info, info.get("gate"))
        destination = publication(info, git)
    info["origin_hash"] = digest(destination["push"].encode())
    current = Path(info["gate"]).parent.parent if status == "managed" else None
    if action == "activate" and current:
        return dict(action=action, status="unchanged", generation=info["generation"], build=info["build"])
    if not current and action != "activate":
        raise ValueError("No pstack-managed registration to change")
    preview = dict(action=action, publication=destination, main=info["main"], state=str(state), origin_sha256=info["origin_hash"],
                   config_sha256=file_hash(config), head=info["head"], policy=info["policy"],
                   current=info.get("generation"), previous=info.get("previous"), status="preview")
    if pilot:
        preview.update(receipt=info["receipt"], worktrees=info["worktrees"], checkout=info["root"],
                       checkout_branch=info["branch"],
                       current_remote=pilot.REMOTE if info.get("from_pilot") else REMOTE,
                       current_gate=info["gate"], current_build=info["build"])
    if current:
        preview["current_manifest"] = file_hash(current.parent / "manifest.json")
        with idle(current, info):
            pass
    if action in ("activate", "upgrade"):
        if not binary.is_file() or binary.parent.is_symlink() or not os.access(binary, os.X_OK):
            raise ValueError("Prepare the pinned build first, then preview the operation again.")
        preview["license_sha256"] = file_hash(binary.with_name("LICENSE"))
        if current and info["build"] == binary.parent.name:
            if (info["revision"] != revision or file_hash(Path(info["binary"])) != file_hash(binary)
                    or file_hash(current / "LICENSE") != preview["license_sha256"]):
                raise ValueError("The same build identifier has different contents. Reject this build.")
            return dict(action=action, status="unchanged", generation=info["generation"], build=info["build"])
        if revision not in CUSTODY_SCHEMAS:
            raise ValueError("Review the target revision and database custody rules before staging.")
        if not info["policy"]["default_commit"]:
            raise ValueError("Resolve the local origin/HEAD before activating or upgrading.")
        branch = git("symbolic-ref", "refs/remotes/origin/HEAD").removeprefix("refs/remotes/origin/")
        preview.update(branch=branch, revision=revision, build=binary.parent.name, binary_sha256=file_hash(binary),
                       config_policy=digest(CONFIG.encode()), effect="Register a new private gate for every linked worktree.")
        if info.get("from_pilot"):
            if staged is None:
                retained = sorted(path.name for path in state.glob("????????"))
                name = digest(json.dumps([preview, retained], sort_keys=True).encode())[:8]
                staged = generation(state, name)
            preview.update(target_remote=REMOTE, target_generation=staged.parent.name,
                           target_gate=str(gate_path(staged, info["main"])),
                           effect="Upgrade to PStack Gatekeeper and retain the pilot history for rollback.")
    elif action == "rollback" and pilot:
        previous = pilot.generation(pilot.location(info), info["previous"])
        url = str(gate_path(previous, info["main"]))
        saved = pilot.verify(info, previous, git)
        if file_hash(previous.parent / "manifest.json") != info["pilot_manifest"]:
            raise ValueError("The retained pilot receipt changed. Leave the registration unchanged.")
        with idle(previous, info):
            pass
        preview.update(target_manifest=info["pilot_manifest"], build=saved["build"], revision=saved["revision"],
                       target_remote=pilot.REMOTE, target_gate=url,
                       effect="Restore the previous PStack installation and its own history.")
    elif action == "rollback" and info["previous"]:
        previous = generation(state, info["previous"])
        url = str(gate_path(previous, info["main"]))
        verify_replacement_routes(info, git, url)
        saved = verify(info, previous, git)
        with idle(previous, info):
            pass
        preview.update(target_manifest=file_hash(previous.parent / "manifest.json"), build=saved["build"],
                       revision=saved["revision"], effect="Restore the previous build and its own history.")
    else:
        preview["target"] = "deactivated"
        preview["effect"] = "Remove only the managed remote. Keep private data and any team requirement."
    if pilot:
        gate = preview["current_gate"] if info.get("from_pilot") else preview["target_gate"]
        verify_gate_origin(git, gate, destination)
        source, target_key = preview["current_remote"], preview["target_remote"]
        verify_activation_routes(info, git, preview["target_gate"], target_key)
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "config"
            shutil.copyfile(config, copy)
            switch_remote(git, copy, source, target_key, preview["target_gate"])
            preview["target_config_sha256"] = file_hash(copy)
            switch_remote(git, copy, target_key, source, preview["current_gate"])
            if file_hash(copy) != preview["config_sha256"]:
                raise ValueError("Git cannot restore the exact configuration. Keep this registration unchanged.")
    preview["digest"] = digest(json.dumps(preview, sort_keys=True).encode())
    return preview


@contextmanager
def config_lock(config):
    lock = config.with_name(config.name + ".lock")
    def interrupt(signum, frame):
        raise InterruptedError("Interrupted while changing the managed registration")

    with lock.open("xb") as stream:
        handlers = {}
        try:
            for sig in (signal.SIGTERM, signal.SIGHUP):
                handlers[sig] = signal.signal(sig, interrupt)
            yield stream
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)
            if lock.exists() and os.path.samestat(os.fstat(stream.fileno()), lock.lstat()):
                lock.unlink()


def lock_identity(entry):
    return [entry.st_dev, entry.st_ino]


def hold_worktree_locks():
    with ExitStack() as locks:
        try:
            streams = [locks.enter_context(config_lock(Path(path))) for path in sys.argv[2:]]
        except OSError:
            return
        print(json.dumps([lock_identity(os.fstat(f.fileno())) for f in streams]), flush=True)
        sys.stdin.buffer.read(1)


@contextmanager
def lock_worktrees(git, folders):
    paths = [Path(git("-C", folder, "rev-parse", "--absolute-git-dir")) / "config.worktree" for folder in folders]
    command = 'import runpy,sys; runpy.run_path(sys.argv[1])["hold_worktree_locks"]()'
    with subprocess.Popen([sys.executable, "-IB", "-c", command, __file__, *paths],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as owner:
        ready = owner.stdout.readline()
        if not ready:
            raise ValueError("Cannot lock every Git worktree. Keep the registration unchanged.")
        expected = json.loads(ready)

        def check():
            current = [lock_identity(path.with_suffix(".worktree.lock").lstat()) for path in paths]
            if owner.poll() is not None or current != expected:
                raise ValueError("Git worktree lock changed during staging")

        check()
        yield check
    if owner.returncode:
        raise ValueError("Check the worktree locks and active registration before continuing.")


def switch(action, accepted, repo, git, binary, revision, *, notices=None):
    info = repo()
    plan = proposal(action, info, git, binary, revision)
    if accepted is None or plan["status"] == "unchanged":
        return plan
    if plan["digest"] != accepted:
        raise ValueError("Approval is stale. Review the current lifecycle preview.")
    with ExitStack() as staging:
        return apply_switch(action, repo, git, binary, revision, info, plan, staging, notices)


def apply_switch(action, repo, git, binary, revision, info, plan, staging, notices):
    state = location(info)
    target = None
    if action in ("activate", "upgrade"):
        target = generation(state, plan.get("target_generation") or secrets.token_hex(4))
        if action == "activate":
            verify_activation_routes(info, git, str(gate_path(target, info["main"])))
        elif "target_remote" not in plan:
            verify_replacement_routes(info, git, str(gate_path(target, info["main"])))
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    private(state)
    config = Path(info["main"]) / ".git/config"
    current = Path(info["gate"]).parent.parent if info.get("gate") else None
    if target:
        target.parent.mkdir(mode=0o700)
        staging.callback(shutil.rmtree, target.parent)
        target_manifest = stage(target, info, binary, plan)
        if notices is not None:
            (target / "THIRD-PARTY-NOTICES.txt").write_bytes(notices)
        verify(info, target, git)
        sync_generation(target.parent)
        for folder in (state, state.parent, state.parent.parent, state.parent.parent.parent):
            sync_directory(folder)
    elif "target_gate" in plan:
        target = Path(plan["target_gate"]).parent.parent
        target_manifest = plan["target_manifest"]
    elif action == "rollback" and info["previous"]:
        target = generation(state, info["previous"])
    with config_lock(config) as pending, ExitStack() as stack:
        lock = Path(pending.name)
        active = repo()
        if proposal(action, active, git, binary, revision, target) != plan:
            raise ValueError("Gate changed while waiting for the Git lock")
        if current:
            current_lock = stack.enter_context(idle(current, info))
        restoring = action == "rollback" and "target_gate" in plan
        if target:
            verify_target = info["pilot"].verify if restoring else verify
            verify_target(info, target, git)
            target_lock = stack.enter_context(idle(target, info))
        if file_hash(config) != plan["config_sha256"] or publication(info, git) != plan["publication"]:
            raise ValueError("Git settings changed during staging")
        if not info.get("from_pilot"):
            remote_config(git, info, info.get("gate"))
        with tempfile.TemporaryDirectory(dir=state) as tmp:
            copy = Path(tmp) / "config"
            shutil.copyfile(config, copy)
            if target:
                url = str(gate_path(target, info["main"]))
                if "target_remote" in plan:
                    switch_remote(git, copy, plan["current_remote"], plan["target_remote"], url)
                else:
                    git("config", "--file", str(copy), REMOTE, url)
                if git("ls-remote", "--get-url", url) != url:
                    raise ValueError("Git would rewrite the managed URL")
            else:
                git("config", "--file", str(copy), "--unset", REMOTE)
            pending.write(copy.read_bytes())
        pending.flush()
        os.fchmod(pending.fileno(), config.stat().st_mode & 0o777)
        os.fsync(pending.fileno())
        marker = state / "registered"
        if "target_remote" in plan:
            check_locks = stack.enter_context(lock_worktrees(git, plan["worktrees"]))
            active = repo()
            if (active["status"] != "managed" or active["gate"] != plan["current_gate"]
                    or active["worktrees"] != plan["worktrees"] or active["publication"] != plan["publication"]
                    or active["head"] != plan["head"] or active["branch"] != plan["checkout_branch"]
                    or active["policy"] != plan["policy"] or active["receipt"] != plan["receipt"]
                    or file_hash(current.parent / "manifest.json") != plan["current_manifest"]):
                raise ValueError("Gate registration changed during staging")
            verify_gate_origin(git, active["gate"], plan["publication"])
            check_idle(current, info, current_lock)
            try:
                verify_target(active, target, git)
                verify_gate_origin(git, url, plan["publication"])
                if file_hash(target.parent / "manifest.json") != target_manifest:
                    raise ValueError("Target receipt changed during staging")
                check_idle(target, info, target_lock)
                if not restoring:
                    entry = (target.parent / "registered").lstat()
                    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
                        raise ValueError("Invalid staged registration marker")
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                staging.pop_all()
                raise
            verify_activation_routes(active, git, url, plan["target_remote"])
            if file_hash(lock) != plan["target_config_sha256"]:
                raise ValueError("Pending Git configuration changed during staging")
        elif marker.is_symlink():
            raise ValueError("Unexpected registration marker")
        elif target:
            if current:
                verify_replacement_routes(active, git, url)
            else:
                verify_activation_routes(active, git, url)
        if ("branch" in plan
                and git("symbolic-ref", "refs/remotes/origin/HEAD") != "refs/remotes/origin/" + plan["branch"]):
            raise ValueError("The origin/HEAD branch changed during staging. Review a new preview.")
        if (not os.path.samestat(os.fstat(pending.fileno()), lock.lstat())
                or file_hash(config) != plan["config_sha256"]):
            raise ValueError("Git configuration or lock changed during staging")
        check_includes(git, active["worktrees"])
        if "target_remote" in plan:
            check_locks()
        if not target:
            marker.unlink(missing_ok=True)
        # Once replacement starts, even an interrupt must leave the target intact.
        staging.pop_all()
        os.replace(lock, config)
        sync_directory(config.parent)
        if target and "target_remote" not in plan:
            marker.touch(exist_ok=True)
        sync_directory(state)
        result = repo()
        if (target and (result["status"] != "managed" or result.get("gate") != url)
                or (not target and result["status"] not in ("off", "required"))):
            raise ValueError("Check the managed remote after the switch. Do not publish.")
    return dict(action=action, status=result["status"], generation=result.get("generation"),
                build=result.get("build"), reason=result["reason"])
