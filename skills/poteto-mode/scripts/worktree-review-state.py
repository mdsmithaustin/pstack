import argparse
import hashlib
import json
import os
import stat
import subprocess
from contextlib import ExitStack
from pathlib import Path


def stat_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def entry_state(root, path):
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
            return {"git_mode": "missing"}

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


def exact_records(payload, separator, path):
    records = []
    for record in payload.split(b"\0")[:-1]:
        metadata, name = record.split(separator, 1)
        if name != os.fsencode(path):
            raise ValueError("path also selects other entries")
        records.append(metadata.decode("ascii"))
    return records


def review_state(directory, path, retained_admin):
    config_keys = {"GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM"}
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_") or key in config_keys}
    command = ["git", "--no-optional-locks", "-c", "core.sparseCheckout=false", "--literal-pathspecs", "-C", str(directory)]
    if retained_admin is not None:
        command += [f"--git-dir={retained_admin}", f"--work-tree={directory}"]

    def git(*args):
        return subprocess.check_output(command + list(args), env=env, stderr=subprocess.DEVNULL)

    if retained_admin is None:
        checkout = os.fsdecode(git("rev-parse", "--show-toplevel").removesuffix(b"\n"))
        if not os.path.samefile(directory, checkout):
            raise ValueError("expected the checkout root")
    head = git("rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    index = Path(os.fsdecode(git("rev-parse", "--path-format=absolute", "--git-path", "index").removesuffix(b"\n")))
    before = index.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("expected a retained index file")

    if retained_admin is not None:
        snapshot = {
            "index": entry_state(index.parent, index.name),
            "entries": hashlib.sha256(git("ls-files", "--stage", "-z")).hexdigest(),
            "flags": hashlib.sha256(git("ls-files", "-v", "-z")).hexdigest(),
        }
    else:
        entries = exact_records(git("ls-files", "--stage", "-z", "--", path), b"\t", path)
        tree = exact_records(git("ls-tree", "-r", "-z", head, "--", path), b"\t", path)
        if not entries and not tree:
            raise ValueError("expected an exact tracked path")
        snapshot = {
            "index": entries,
            "flags": exact_records(git("ls-files", "-v", "-z", "--", path), b" ", path),
            "worktree": entry_state(directory, path),
        }

    current_head = git("rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")
    if stat_identity(index.lstat()) != stat_identity(before) or current_head != head:
        raise ValueError("index or HEAD changed")
    snapshot["head"] = head
    snapshot["path"] = path
    snapshot["directory"] = str(directory)
    snapshot["retained_admin"] = str(retained_admin) if retained_admin is not None else None
    snapshot["fingerprint"] = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    return snapshot


def main():
    parser = argparse.ArgumentParser(description="Report metadata and fingerprint for private worktree review")
    parser.add_argument("directory", type=Path)
    parser.add_argument("path", nargs="?")
    parser.add_argument("--retained-admin", type=Path)
    parser.add_argument("--expect")
    args = parser.parse_args()
    if (args.path is None) == (args.retained_admin is None):
        parser.error("supply either a tracked path or --retained-admin")
    try:
        state = review_state(args.directory, args.path, args.retained_admin)
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.exit(2, "Cannot establish review state; hold the worktree.\n")
    if args.expect is not None and state["fingerprint"] != args.expect:
        parser.exit(1, "Review state changed; hold for renewed review.\n")
    print(json.dumps(state, sort_keys=True))


if __name__ == "__main__":
    main()
