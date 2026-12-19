import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path


def stat_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def entry_at(root, path):
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("expected a repository-relative path")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        directory = os.open(root, directory_flags)
        stack.callback(os.close, directory)
        try:
            for part in parts[:-1]:
                directory = os.open(part, directory_flags, dir_fd=directory)
                stack.callback(os.close, directory)
            name = parts[-1]
            before = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            yield None
            return
        yield directory, name, before


def entry_state(root, path):
    with entry_at(root, path) as entry:
        if entry is None:
            return {"git_mode": "missing"}
        directory, name, before = entry
        if stat.S_ISLNK(before.st_mode):
            mode = "120000"
            digest = hashlib.sha256(os.fsencode(os.readlink(name, dir_fd=directory))).hexdigest()
        elif stat.S_ISREG(before.st_mode):
            mode = "100755" if before.st_mode & stat.S_IXUSR else "100644"
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                if stat_identity(os.fstat(stream.fileno())) != stat_identity(before):
                    raise ValueError("entry changed")
                content = hashlib.sha256()
                for chunk in iter(lambda: stream.read(65536), b""):
                    content.update(chunk)
                digest = content.hexdigest()
        else:
            raise ValueError("entry requires operator-local handling")

        after = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if stat_identity(before) != stat_identity(after):
            raise ValueError("entry changed")
        return {"git_mode": mode, "permissions": stat.S_IMODE(before.st_mode), "digest": digest}


def nul_records(stream):
    remainder = b""
    for chunk in iter(lambda: stream.read(65536), b""):
        records = (remainder + chunk).split(b"\0")
        remainder = records.pop()
        yield from records
    if remainder:
        raise ValueError("incomplete Git metadata")


def exact_records(stream, separator, path):
    records = []
    for record in nul_records(stream):
        metadata, name = record.split(separator, 1)
        if name != os.fsencode(path):
            raise ValueError("path also selects other entries")
        records.append(metadata.decode("ascii"))
    return records


def git_reader(directory, retained_admin):
    config_keys = {"GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM"}
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") or key in config_keys}
    command = ["git", "--no-optional-locks", "-c", "core.sparseCheckout=false", "--literal-pathspecs", "-C", str(directory)]
    if retained_admin is not None:
        command += [f"--git-dir={retained_admin}", f"--work-tree={directory}"]

    @contextmanager
    def git_stream(*args):
        with subprocess.Popen(command + list(args), env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            try:
                yield process.stdout
            except BaseException:
                process.kill()
                raise
            status = process.wait()
            if status:
                raise subprocess.CalledProcessError(status, process.args)

    def git(*args):
        with git_stream(*args) as stdout:
            return stdout.read()

    if retained_admin is None:
        checkout = os.fsdecode(git("rev-parse", "--show-toplevel").removesuffix(b"\n"))
        if not os.path.samefile(directory, checkout):
            raise ValueError("expected the checkout root")
    return git, git_stream


def index_info(git):
    index = Path(os.fsdecode(git("rev-parse", "--path-format=absolute", "--git-path", "index").removesuffix(b"\n")))
    before = index.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("expected a retained index file")
    return index, before


def stage_metadata(metadata):
    mode, object_id, stage = metadata.split()
    if (not re.fullmatch(r"[0-7]{6}", mode) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", object_id)
            or stage not in ("0", "1", "2", "3")):
        raise ValueError("invalid stage metadata")
    return {"mode": mode, "stage": int(stage)}


def stage_record(record):
    metadata, path = record.split(b"\t", 1)
    if not path:
        raise ValueError("missing index path")
    return {**stage_metadata(metadata.decode("ascii")), "path": os.fsdecode(path)}


def flag_record(record):
    raw_flag, raw_path = record.split(b" ", 1)
    flag = raw_flag.decode("ascii")
    if len(flag) != 1 or flag.upper() not in "HSMRCK?U" or not raw_path:
        raise ValueError("invalid flag metadata")
    return flag, os.fsdecode(raw_path)


def index_digest(stream, parse_record):
    digest = hashlib.sha256()
    for record in nul_records(stream):
        parse_record(record)
        digest.update(record)
        digest.update(b"\0")
    return digest.hexdigest()


def stage_inventory(directory, retained_admin):
    git, git_stream = git_reader(directory, retained_admin)
    index, before = index_info(git)
    with git_stream("ls-files", "--unmerged", "-z") as stdout:
        entries = []
        for record in nul_records(stdout):
            entry = stage_record(record)
            if entry["stage"] == 0:
                raise ValueError("unexpected merged entry")
            entries.append(entry)
    if stat_identity(index.lstat()) != stat_identity(before):
        raise ValueError("index changed")
    return entries


def flagged_inventory(directory):
    git, git_stream = git_reader(directory, None)
    index, before = index_info(git)
    entries = []
    with git_stream("ls-files", "-v", "-z") as stdout:
        for record in nul_records(stdout):
            flag, path = flag_record(record)
            if flag != "S" and not flag.islower():
                continue
            with entry_at(directory, path) as entry:
                if entry is not None:
                    entries.append({"path": path, "flag": flag})
    if stat_identity(index.lstat()) != stat_identity(before):
        raise ValueError("index changed")
    return entries


def review_state(directory, path, retained_admin):
    git, git_stream = git_reader(directory, retained_admin)
    head = git("rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    index, before = index_info(git)

    if retained_admin is not None:
        index_state = entry_state(index.parent, index.name)
        with git_stream("ls-files", "--stage", "-z") as stdout:
            entries_digest = index_digest(stdout, stage_record)
        with git_stream("ls-files", "-v", "-z") as stdout:
            flags_digest = index_digest(stdout, flag_record)
        snapshot = {
            "index": index_state,
            "entries": entries_digest,
            "flags": flags_digest,
        }
    else:
        with git_stream("ls-files", "--stage", "-z", "--", path) as stdout:
            entries = exact_records(stdout, b"\t", path)
        with git_stream("ls-tree", "-r", "-z", head, "--", path) as stdout:
            tree = exact_records(stdout, b"\t", path)
        if not entries and not tree:
            raise ValueError("expected an exact tracked path")
        with git_stream("ls-files", "-v", "-z", "--", path) as stdout:
            flags = exact_records(stdout, b" ", path)
        snapshot = {
            "index": entries,
            "flags": flags,
            "worktree": entry_state(directory, path),
            "status": git("status", "--porcelain", "-z", "--no-renames", "--untracked-files=all",
                          "--ignore-submodules=none", "--", path).hex(),
        }

    current_head = git("rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    if stat_identity(index.lstat()) != stat_identity(before) or current_head != head:
        raise ValueError("index or HEAD changed")
    snapshot["head"] = head
    snapshot["path"] = path
    snapshot["directory"] = str(directory)
    snapshot["retained_admin"] = str(retained_admin) if retained_admin is not None else None
    common = Path(os.fsdecode(git("rev-parse", "--path-format=absolute", "--git-common-dir").removesuffix(b"\n"))).resolve(strict=True)
    snapshot["common_directory"] = str(common)
    roots = [common, index.parent.resolve(strict=True)]
    if retained_admin is None:
        roots.append(directory.resolve(strict=True))
    roots.extend(Path(os.fsdecode(record.removeprefix(b"worktree "))).resolve()
                 for record in git("worktree", "list", "--porcelain", "-z").split(b"\0")
                 if record.startswith(b"worktree "))
    return snapshot, roots


def validate_receipt(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        raise ValueError("unsafe receipt")


@contextmanager
def receipt_directory(roots):
    temporary = Path(tempfile.gettempdir()).resolve(strict=True)
    if any(temporary.is_relative_to(root) for root in roots):
        raise ValueError("receipt must be outside the repository")
    with ExitStack() as stack:
        directory = os.open(temporary, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, directory)
        info = os.fstat(directory)
        if info.st_uid not in (0, os.getuid()) or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX):
            raise ValueError("unsafe temporary directory")
        header = f"pstack-worktree-review-v1:{info.st_dev}:{info.st_ino}\0".encode("ascii")
        yield directory, header


def receipt_name(handle):
    if not re.fullmatch(r"[0-9a-f]{32}", handle):
        raise ValueError("invalid receipt handle")
    return f"pstack-worktree-review-{handle}"


def read_receipt(directory, header, name):
    length = len(header) + hashlib.sha256().digest_size
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        validate_receipt(info)
        stored = stream.read(length + 1)
    if len(stored) != length or not stored.startswith(header):
        raise ValueError("invalid receipt")
    return stored[len(header):], info


@contextmanager
def review_receipt(state, roots, expected):
    digest = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).digest()
    handle = secrets.token_hex(16) if expected is None else expected
    name = receipt_name(handle)

    with receipt_directory(roots) as (directory, header):
        if expected is None:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            created = None
            try:
                try:
                    created = os.fstat(fd)
                    with os.fdopen(fd, "wb", closefd=False) as stream:
                        validate_receipt(created)
                        payload = header + digest
                        if stream.write(payload) != len(payload):
                            raise OSError("incomplete receipt write")
                finally:
                    os.close(fd)
            except BaseException:
                if created is not None:
                    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if (os.path.samestat(created, current) and stat.S_ISREG(current.st_mode)
                            and current.st_uid == os.getuid()):
                        os.unlink(name, dir_fd=directory)
                raise
            try:
                yield handle, True
            except BaseException:
                stored, before = read_receipt(directory, header, name)
                if os.path.samestat(created, before) and secrets.compare_digest(stored, digest):
                    unlink_verified_receipt(directory, name, before)
                raise
            return

        stored, _ = read_receipt(directory, header, name)
        yield handle, secrets.compare_digest(stored, digest)


def unlink_verified_receipt(directory, name, before):
    if stat_identity(os.stat(name, dir_fd=directory, follow_symlinks=False)) != stat_identity(before):
        raise ValueError("receipt changed")
    os.unlink(name, dir_fd=directory)


def retire_receipt(handle):
    name = receipt_name(handle)
    with receipt_directory(()) as (directory, header):
        _, before = read_receipt(directory, header, name)
        unlink_verified_receipt(directory, name, before)


def review_metadata(state):
    if state["retained_admin"] is not None:
        return {}
    return {
        "index": [stage_metadata(entry) for entry in state["index"]],
        "flags": state["flags"],
        "worktree": {key: value for key, value in state["worktree"].items() if key in ("git_mode", "permissions")},
    }


def main():
    parser = argparse.ArgumentParser(description="Report metadata and compare private worktree review state")
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("path", nargs="?")
    parser.add_argument("--retained-admin", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--expect")
    action.add_argument("--inventory", action="store_true")
    action.add_argument("--flagged", action="store_true")
    action.add_argument("--retire")
    args = parser.parse_args()
    if args.retire is not None:
        if any(value is not None for value in (args.directory, args.path, args.retained_admin)):
            parser.error("retire accepts only an approval handle")
    elif args.directory is None:
        parser.error("supply a directory")
    elif args.flagged:
        if args.path is not None or args.retained_admin is not None:
            parser.error("flagged inventory accepts only a checkout directory")
    elif args.inventory:
        if args.path is not None:
            parser.error("inventory accepts a directory, with optional retained admin")
    elif (args.path is None) == (args.retained_admin is None):
        parser.error("supply either a tracked path or --retained-admin")
    try:
        if args.retire is not None:
            retire_receipt(args.retire)
            result = {"status": "retired"}
        elif args.inventory:
            result = stage_inventory(args.directory, args.retained_admin)
        elif args.flagged:
            result = flagged_inventory(args.directory)
        else:
            state, roots = review_state(args.directory, args.path, args.retained_admin)
            metadata = review_metadata(state) if args.expect is None else {}
            with review_receipt(state, roots, args.expect) as (handle, matches):
                if not matches:
                    parser.exit(1, "Review state changed; hold for renewed review.\n")
                if args.expect is None:
                    print(json.dumps({"status": "recorded", "approval": handle, **metadata}, sort_keys=True), flush=True)
                    return
                result = {"status": "match"}
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        parser.exit(2, "Cannot retire review receipt.\n" if args.retire is not None else "Cannot establish review state; hold the worktree.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
