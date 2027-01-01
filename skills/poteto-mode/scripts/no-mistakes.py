#!/usr/bin/env python3
"""Manage a private gate, audit a checkout or plan one review. Never launch a run."""
import argparse
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

DATA = Path(__file__).resolve().with_suffix("")
CONTRACT = json.loads((DATA / "gatekeeper.json").read_bytes())
if CONTRACT["schema"] != 1:
    raise ValueError("Unsupported Gatekeeper release contract")
REV = CONTRACT["revision"]
SHA256 = CONTRACT["source"]["sha256"]
RELEASE = "https://github.com/mdsmithaustin/pstack-builds/releases/download/gatekeeper-v" + CONTRACT["version"]
MODELS = ".agents/anyharness-models.md"
PROVIDERS = {"claude-code": "claude", "codex": "codex", "grok": "grok"}
HARNESS = (*PROVIDERS, "fx", "hermes", "pi")


def managed():
    spec = importlib.util.spec_from_file_location("pstack_managed", DATA / "managed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def target():
    machine = platform.machine()
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)
    return CONTRACT["targets"].get(f"{platform.system().lower()}-{arch}")


def runtime():
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    if not cache.is_absolute():
        raise ValueError("Use an absolute cache path")
    pin = target()
    if pin:
        key = pin["source_key"]
    else:
        inputs = f"{platform.system()} {platform.machine()} {SHA256} {CONTRACT['patch']['sha256']}"
        key = hashlib.sha256(inputs.encode()).hexdigest()[:24]
    return cache / "pstack" / "no-mistakes" / key


def unpack(archive, work):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Unexpected no-mistakes source digest")
    with tarfile.open(archive) as source:
        source.extractall(work, filter="data")
    return work / ("no-mistakes-" + REV)


def download(work, kind="source"):
    name = CONTRACT[kind]["name"]
    path = work / name
    subprocess.run(["curl", "--disable", "-fsSL", "--max-time", "120", "-o", path, f"{RELEASE}/{name}"], check=True)
    return path


def verified(data, asset):
    if hashlib.sha256(data).hexdigest() != asset["sha256"]:
        raise ValueError(f"Gatekeeper {asset['name']} SHA-256 mismatch")
    return data


def cached_binary(binary):
    if binary.is_symlink() or binary.parent.is_symlink():
        return False
    return binary.is_file() and os.access(binary, os.X_OK)


def require_python():
    if sys.version_info < (3, 14):
        raise ValueError("Preparing the trial needs Python 3.14 or later")


def prepare(archive=None, patch=None):
    require_python()
    target = runtime()
    binary = target / "no-mistakes"
    if cached_binary(binary):
        return binary
    if binary.exists() or binary.is_symlink() or target.is_symlink():
        raise ValueError("Invalid private build cache. Inspect it before preparing again.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        work = Path(directory)
        source = unpack(archive or download(work), work)
        changes = verified((patch or download(work, "patch")).read_bytes(), CONTRACT["patch"])
        subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", "-"], input=changes, cwd=source, check=True)
        dist = work / "dist"
        dist.mkdir()
        env = dict(os.environ, GOWORK="off", GOTOOLCHAIN="local", GOFLAGS="")
        packages = ["cmd/no-mistakes", "internal/git", "internal/agent", "internal/config", "internal/cli",
                    "internal/daemon", "internal/db", "internal/pipeline/steps"]
        tests = subprocess.run(["go", "test", "-json", "-mod=readonly", "-count=1", "-run", "^TestPstack",
                                *("./" + package for package in packages)],
                               cwd=source, env=env, text=True, stdout=subprocess.PIPE)
        if tests.returncode:
            print(tests.stdout, file=sys.stderr)
            tests.check_returncode()
        passed = {event["Package"].removeprefix("github.com/kunchenguid/no-mistakes/")
                  for event in map(json.loads, tests.stdout.splitlines())
                  if event["Action"] == "pass" and event.get("Test")}
        if missing := set(packages) - passed:
            raise ValueError(f"No passing wrapper tests in {sorted(missing)}")
        build_id = target.name
        if not re.fullmatch(r"[0-9a-f]{24}", build_id):
            raise ValueError("Invalid private build identifier")
        linker_flags = f"-X github.com/kunchenguid/no-mistakes/internal/ipc.PstackBuild={build_id}"
        subprocess.run(["go", "build", "-mod=readonly", "-trimpath", "-ldflags", linker_flags,
                        "-o", dist / binary.name, "./cmd/no-mistakes"], cwd=source, env=env, check=True)
        shutil.copyfile(source / "LICENSE", dist / "LICENSE")
        try:
            dist.rename(target)
        except OSError:
            if not cached_binary(binary):
                raise
    return binary


def release():
    local = runtime()
    pin = target()
    if pin and local.name == pin["source_key"]:
        binary = pin["binary"]
        return local.with_name(pin["key"]), f"{RELEASE}/{binary['name']}", binary["sha256"]
    return local, None, None


def notices():
    asset = target()["notices"]
    data = (DATA / (asset["name"] + ".gz")).read_bytes()
    return verified(gzip.decompress(data), asset)


def install_notices(directory):
    path = directory / "THIRD-PARTY-NOTICES.txt"
    data = notices()
    if path.is_symlink():
        raise ValueError("Linked release notices in the private build cache")
    if not path.exists() or path.read_bytes() != data:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            pending = Path(tmp) / path.name
            pending.write_bytes(data)
            pending.replace(path)


def install(prebuilt=None):
    require_python()
    target, url, digest = release()
    binary = target / "no-mistakes"
    if not url:
        if prebuilt:
            raise ValueError("The pinned PStack Gatekeeper release needs the matching skill "
                             "on Apple silicon, Linux ARM64 or Linux x86-64.")
        return prepare()
    if cached_binary(binary) and not prebuilt:
        install_notices(target)
        return binary
    if not cached_binary(binary) and (binary.exists() or binary.is_symlink() or target.is_symlink()):
        raise ValueError("Invalid private build cache. Inspect it before preparing again.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        dist = Path(directory) / "dist"
        dist.mkdir()
        executable = dist / binary.name
        if prebuilt:
            shutil.copyfile(prebuilt, executable)
        else:
            try:
                subprocess.run(["curl", "--disable", "-fsSL", "--max-time", "300", "-o", executable, url],
                               check=True)
            except subprocess.CalledProcessError as error:
                raise ValueError("PStack Gatekeeper release download failed. "
                                 "Retry or use prepare --prebuilt PATH.") from error
        if hashlib.sha256(executable.read_bytes()).hexdigest() != digest:
            raise ValueError("PStack Gatekeeper release SHA-256 mismatch. "
                             "Use prepare --prebuilt PATH with the pinned release for this platform.")
        if cached_binary(binary):
            install_notices(target)
            return binary
        executable.chmod(0o700)
        shutil.copyfile(DATA / "LICENSE", dist / "LICENSE")
        install_notices(dist)
        try:
            dist.rename(target)
        except OSError:
            if not cached_binary(binary):
                raise
    return binary


def section(path, harness):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Review the model file directly before using a linked path")
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError("Expected a regular model file of at most 1 MiB")
    sections = {"": {}}
    current = sections[""]
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("## "):
            name = line[3:].strip()
            if name in sections:
                raise ValueError("Duplicate models section")
            current = sections[name] = {}
        elif line and not line.startswith("#") and ":" in line:
            roles, value = line.split(":", 1)
            for role in roles.split(","):
                current.setdefault(role.strip(), []).append(value.strip())
    return sections.get(harness, sections[""])


def resolve(maps, role, provider, parent):
    for key in (role, "default"):
        values = next((mapping[key] for mapping in maps if key in mapping), None)
        if values is not None:
            if len(values) != 1 or "," in values[0]:
                raise ValueError(f"{role} needs one unambiguous arm")
            arm = values[0]
            break
    else:
        arm = "inherit-parent"
    if arm in ("inherit-parent", "auto"):
        if not parent:
            raise ValueError(f"{role} needs the launching session's --parent model@effort")
        arm = parent
    if "/" in arm:
        provider, arm = arm.split("/", 1)
    if provider not in PROVIDERS.values():
        raise ValueError(f"{role} needs a supported provider, use --provider for a multi-provider session")
    match = re.fullmatch(r"([A-Za-z0-9._][A-Za-z0-9._/-]{0,255})@(minimal|low|medium|high|xhigh|max)", arm)
    if not match or any(p in ("", ".", "..") or p.startswith("-") for p in match[1].split("/")):
        raise ValueError(f"{role} needs a pinnable model with explicit supported effort")
    return dict(agent=provider, model=match[1], effort=match[2])


def profiles(root, home, repo, args):
    provider = PROVIDERS.get(args.harness, args.provider)
    if args.provider and args.provider != provider:
        raise ValueError("Provider conflicts with launching harness")
    maps = [section(base / MODELS, args.harness) for base in (root, home)]

    def select(role):
        return resolve(maps, role, provider, args.parent)

    return dict(select("trail-reviewer"), pstack=dict(repo=repo, builder=select(args.builder),
                                                     prose=select("judgment-and-prose")))


def git(*args):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_ALLOW_PROTOCOL="")
    # Remove only Git's record terminator. CR and LF can be part of a URL.
    return subprocess.run(["git", *args], capture_output=True, check=True,
                          env=env, timeout=10).stdout.removesuffix(b"\n").decode()


def optional_git(*args):
    try:
        return git(*args)
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        return None


def policy_at(commit):
    if not commit:
        return None
    rows = git("ls-tree", "--full-tree", commit, "--", ".no-mistakes.yaml")
    return rows.split()[2] if rows else "absent"


def repository(brief=False, *, worktrees=None):
    if "NO_MISTAKES_GATE" in os.environ or "PSTACK_GATEKEEPER_GATE" in os.environ:
        return dict(status="outer-run", reason="Stay within the assigned gate step.")
    try:
        root = git("rev-parse", "--show-toplevel")
    except subprocess.CalledProcessError as error:
        raise ValueError("Run this check inside a Git working tree.") from error
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    main = common.parent if common.name == ".git" and (worktrees is None or str(common.parent) in worktrees) else None
    remotes = git("remote").splitlines()
    branch = optional_git("symbolic-ref", "--quiet", "--short", "HEAD")
    head = optional_git("rev-parse", "--verify", "--quiet", "HEAD")
    default = optional_git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD") if "origin" in remotes else None
    if default and not default.startswith("refs/remotes/origin/"):
        raise ValueError("Unexpected default branch reference for origin")
    cached = optional_git("rev-parse", "--verify", "--quiet", default) if default else None
    current, trusted = policy_at(head), policy_at(cached)
    policy = dict(head=current, default=trusted, default_commit=cached,
                  differs=current != trusted if current and trusted else None)
    info = dict(root=root, main=str(main) if main else None, linked=Path(root) != main,
                branch=branch, head=head, policy=policy, origin="origin" in remotes)
    required = brief or any(value and value != "absent" for value in (current, trusted))
    remote = "no-mistakes" in remotes
    if not remote and main and (managed().location(info) / "registered").exists():
        if "pstack-gatekeeper" in remotes:
            return dict(info, status="conflict",
                        reason="The pilot registration may be retained after an isolated upgrade. "
                               "Verify the owner with readiness --launcher and the trusted absolute PStack Gatekeeper path. "
                               "Use that launcher's recover command before changing any routing. Do not switch gates.")
        return dict(info, status="conflict", reason="A managed registration lost its remote. Verify and restore the original routing before use.")
    if not remote and not required:
        return dict(info, status="off", reason="No local registration or known gate requirement.")
    if "SANDBOX_NAME" in os.environ:
        return dict(info, status="host", reason="Return the branch and head to the gated host.")
    if not remote:
        return dict(info, status="required", reason="Gate required. Missing local registration.")
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        fetch_url = pool.submit(git, "remote", "get-url", "--all", "no-mistakes")
        push_url = pool.submit(git, "remote", "get-url", "--push", "--all", "no-mistakes")
        configured = pool.submit(git, "config", "--get-all", "remote.no-mistakes.url")
        raw_push = optional_git("config", "--get-all", "remote.no-mistakes.pushurl")
        fetch, push, raw = fetch_url.result(), push_url.result(), configured.result()
    gate = Path(fetch)
    if (fetch != push or raw != fetch or raw_push not in (None, fetch) or "\n" in fetch
            or not gate.is_absolute() or gate.parent.name != "repos"
            or not re.fullmatch(r"[\w-][\w.-]*\.git", gate.name)):
        return dict(info, status="conflict", reason="Expected one matching local gate for fetch and push.")
    adapter = managed()
    if adapter.named(gate.parent.parent, "pstack-nm"):
        if worktrees is not None:
            info["worktrees"] = worktrees
        return adapter.identify(info, gate, git)
    home = Path(os.environ.get("NM_HOME") or Path.home() / ".no-mistakes")
    if (not home.is_absolute() or home.is_symlink() or gate.is_symlink() or gate.parent.is_symlink()
            or not adapter.same_path(gate.parent.resolve(), home.resolve() / "repos")):
        return dict(info, status="conflict", reason="Gate path and upstream home disagree.")
    if (not (gate / "HEAD").is_file() or not (gate / "objects").is_dir()
            or (gate / "hooks").is_symlink() or (gate / "HEAD").is_symlink()):
        return dict(info, status="conflict", reason="Local gate repository is missing or incomplete.")
    for hook in ("pre-receive", "post-receive"):
        path = gate / "hooks" / hook
        if path.is_symlink() or not path.is_file() or not os.access(path, os.X_OK):
            return dict(info, status="conflict", reason=f"Check the gate's {hook} hook.")
    if adapter.named(home, "pstack-nm-trial") or adapter.named(home.resolve(), "pstack-nm-trial"):
        if home.name != "pstack-nm-trial":
            return dict(info, status="trial", route="hold",
                        reason="A private trial cannot publish. Set NM_HOME to the existing trial home "
                               "with the exact name pstack-nm-trial. Do not switch gates.")
        trial_home(gate)
        return dict(info, status="trial", gate=str(gate), reason="Private trial only. No publication.")
    if adapter.named(home, "pstack-gatekeeper-trial") or adapter.named(home.resolve(), "pstack-gatekeeper-trial"):
        return dict(info, status="conflict",
                    reason="Restore the original isolated trial remote. For this recovery invocation only, "
                           "unset NM_HOME, set PSTACK_GATEKEEPER_HOME to the existing trial home and use "
                           "--launcher with the trusted absolute path. Do not switch gates.")
    return dict(info, status="upstream", gate=str(gate), reason="Keep the existing upstream gate.")


def model_preview(info, args):
    root = Path(info["root"])
    local = root / MODELS
    main = Path(info["main"]) / MODELS if info["main"] else None
    result = dict(project=local.is_file(), user=(Path.home() / MODELS).is_file())
    try:
        if main and info["linked"]:
            differs = main.exists() != local.exists() or section(main, args.harness) != section(local, args.harness)
            result["worktree_differs"] = differs
            if differs:
                return dict(result, issue="Reconcile the linked and main checkout model definitions.")
        if args.harness:
            pin = profiles(root, Path.home(), "preview", args)
            review = {name: pin[name] for name in ("agent", "model", "effort")}
            builder = pin["pstack"]["builder"]
            result.update(reviewer=review, builder=builder, prose=pin["pstack"]["prose"],
                          same_model=all(builder[k] == review[k] for k in ("agent", "model")))
    except (OSError, ValueError) as error:
        result["issue"] = str(error)
    return result


def build_status():
    target, url, _ = release()
    binary = target / "no-mistakes"
    return dict(
        revision=REV, key=target.name,
        cached=cached_binary(binary), release=bool(url),
        python_3_14=sys.version_info >= (3, 14),
        tools={name: bool(shutil.which(name)) for name in ("git", "go", "curl")},
    )


def wrapper_offer(build, info=None):
    if not build["tools"]["git"] or {"NO_MISTAKES_GATE", "PSTACK_GATEKEEPER_GATE", "SANDBOX_NAME"} & os.environ.keys():
        return None
    scope = () if info else ("--global",)
    preference = optional_git("config", *scope, "--get", "pstack.noMistakesOffer")
    if preference is not None and preference.lower() in ("false", "no", "off", "0"):
        return None
    preparation = None if build["cached"] else "prepare"
    if not info:
        return preparation
    if info["status"] == "managed":
        return "upgrade" if info["build"] != build["key"] else None
    eligible = info.get("publication") and info["branch"] and info["head"] and info["policy"]["default_commit"]
    if info["status"] == "upstream":
        return "transition" if eligible and info["upstream_cli"] else None
    if info["status"] in ("off", "required"):
        return "activate" if eligible else preparation
    return None


def launcher_status(args):
    launcher = args.launcher
    if "NO_MISTAKES_GATE" in os.environ or "PSTACK_GATEKEEPER_GATE" in os.environ:
        return dict(status="outer-run", reason="Stay within the assigned gate step.")
    if "SANDBOX_NAME" in os.environ:
        return dict(status="host", reason="Check PStack Gatekeeper on the host.")
    if (not launcher.is_absolute() or launcher.resolve() != launcher or launcher.name != "pstack-gatekeeper"
            or not launcher.is_file() or launcher.stat().st_nlink != 1 or not os.access(launcher, os.X_OK)):
        raise ValueError("Restore the trusted PStack Gatekeeper package and supply its absolute launcher path.")
    try:
        result = json.loads(subprocess.check_output([launcher, "status"], timeout=30))
    except subprocess.CalledProcessError as error:
        raise ValueError(json.loads(error.output)["reason"]) from error
    if result["status"] == "off" and args.brief_gated:
        result.update(status="required", reason="The brief requires a gate.")
    return dict(result, launcher=str(launcher), route="hold", offer=None)


def pilot_repository(brief=False, *, inspect=False):
    if "NO_MISTAKES_GATE" in os.environ or "PSTACK_GATEKEEPER_GATE" in os.environ:
        return repository(brief)
    adapter = managed()
    root, worktrees, common = adapter.verify_checkout(git)
    if root is None:
        raise ValueError("Run this check inside a Git working tree.")

    def conflict(reason):
        return dict(status="conflict", reason=reason, worktrees=worktrees)

    if len(worktrees) > 1 and not adapter.routes_agree(git, optional_git, root, worktrees, common):
        return conflict("Gate routing differs across worktrees.")
    info = repository(brief, worktrees=worktrees)
    if info["root"] != str(root):
        raise ValueError("Checkout changed during inspection. Check Git metadata.")
    info["worktrees"] = worktrees
    if info["status"] == "conflict":
        return conflict("Stop publication. " + info["reason"])
    if info["status"] == "host":
        return info
    if info["main"]:
        state = adapter.location(info)
        try:
            registered = adapter.registered(state / "registered")
            isolated = adapter.registered(state.parent.with_name("gatekeeper") / state.name / "registered")
        except (OSError, ValueError):
            if not inspect:
                raise
            return conflict("Cannot verify the registration marker. Stop publication and recover.")
        if registered != (info["status"] == "managed"):
            return conflict("Pilot registration and remote disagree. Verify and restore the original routing.")
        if isolated:
            return conflict("Use the isolated PStack Gatekeeper launcher for recovery.")
    recovery = ("Check trial ownership with --launcher and the trusted absolute PStack Gatekeeper path. "
                "If NM_HOME points to the isolated trial, restore its original remote if needed and "
                "unset NM_HOME only for the isolated invocation with PSTACK_GATEKEEPER_HOME set to "
                "the existing trial home. Do not switch gates.")
    if any("pstack-gatekeeper" in git("-C", folder, "remote").splitlines() for folder in worktrees):
        return conflict(recovery)
    if (adapter.trial_conflict(worktrees, os.getenv("PSTACK_GATEKEEPER_HOME"))
            or adapter.trial_conflict(worktrees, os.getenv("NM_HOME"), legacy_name="pstack-gatekeeper-trial")):
        return conflict(recovery)
    if info["status"] != "trial" and adapter.trial_conflict(worktrees, os.getenv("NM_HOME"), legacy_name="pstack-nm-trial"):
        return conflict("Restore the legacy trial remote before proceeding. Do not switch gates.")
    for ref in {info["head"], info["policy"]["default_commit"]} - {None}:
        if git("ls-tree", "--full-tree", ref, "--", ".pstack-gatekeeper.yaml"):
            status = "off" if inspect and info["status"] == "off" else "conflict"
            return dict(status=status, route="hold", worktrees=worktrees,
                        reason="The installed pilot cannot enforce PStack Gatekeeper trial policy.")
    return info


def readiness(args):
    info = pilot_repository(args.brief_gated, inspect=True)
    if info["status"] in ("outer-run", "host", "conflict") or info.get("route") == "hold":
        return info
    info["private_build"] = build_status()
    binary = upstream_binary(info) if info["status"] == "upstream" else None
    info["upstream_cli"] = bool(binary)
    if binary:
        info["upstream_binary"] = binary
    warnings = []
    if info["status"] in ("off", "required", "upstream") and info["origin"] and info["main"]:
        try:
            info["publication"] = managed().publication(info, git)
        except (ValueError, subprocess.CalledProcessError):
            warnings.append("Cannot verify a single credential-free origin for both pushes and PRs.")
    info["offer"] = wrapper_offer(info["private_build"], info)
    info["models"] = model_preview(info, args)
    if not info["origin"]:
        warnings.append("No origin remote.")
    if not info["branch"] or not info["head"]:
        warnings.append("No branch with a commit is checked out.")
    if info["policy"]["default"] is None:
        warnings.append("No cached origin default policy to compare.")
    if info["policy"]["differs"]:
        warnings.append("Committed policy differs from the cached default. Inspect both before use.")
    if info["status"] == "upstream" and not info["upstream_cli"]:
        warnings.append("Upstream CLI missing or inside the checkout. Keep publication blocked.")
    if info["status"] == "managed" and info["build"] != info["private_build"]["key"]:
        warnings.append("Active version differs from the installed suite. Upgrade only by explicit choice.")
    if info["status"] == "trial" and not info["private_build"]["cached"]:
        warnings.append("Pinned trial build unavailable. Do not substitute the host CLI.")
    if info["models"].get("same_model"):
        warnings.append("Reviewer and builder use the same model. Verify independent sessions.")
    if info["models"].get("issue"):
        warnings.append(info["models"]["issue"])
    info["warnings"] = warnings
    info["unchecked"] = ["live default branch", "effective configuration", "daemon and branch custody",
                         "tool versions and model access"]
    return info


def trial_home(gate):
    home = Path(os.environ.get("NM_HOME", ""))
    adapter = managed()
    if (not home.is_absolute() or home.name != "pstack-nm-trial" or home.is_symlink()
            or not adapter.same_path(gate.resolve(), home.resolve() / "repos" / gate.name)):
        raise ValueError("Only a disposable gate inside the private pstack-nm-trial home can use these flags")
    return home.resolve()


def docs_receipt(gate):
    path = trial_home(gate) / "pstack-docs" / (gate.stem + ".json")
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Expected a regular documentation receipt of at most 64 KiB in the trial home")
    raw = path.read_bytes()
    receipt = json.loads(raw.decode("utf-8"))
    if not isinstance(receipt, dict) or receipt.get("repo") != gate.stem:
        raise ValueError("Documentation receipt does not match this gate")
    return receipt, hashlib.sha256(raw).hexdigest()


COORDINATION = """Keep each gate turn within its assigned duty. Do not spawn another reviewer or delegate.
Review owns static diff and assertion inspection. Leave runtime validation to Test.
For repairs, verify the changed behavior with the smallest relevant check.
Test owns the configured baseline and live scenarios. Use the supplied successful baseline on this revision.
Do not repeat a successful command with the same inputs and environment unless a required check demands it.
Exercise uncovered public behavior. The verification plan alone is not evidence of a pass.
Document owns remaining documentation edits. Lint owns static checks, including when combined with Document.
Preserve required checks, independent decisions, and operator gates. Report gaps instead of assuming coverage.
"""


def coordinated_restrictions(path):
    if not path.is_file() or path.stat().st_size > 16384:
        raise ValueError("Expected a regular caller restrictions file of at most 16 KiB")
    original = path.read_bytes()
    merged = original + b"\n\n" + COORDINATION.encode()
    if not original.decode("utf-8").strip() or b"\x00" in original or len(merged) > 16384:
        raise ValueError("Empty, invalid or oversized combined caller restrictions")
    return merged


def private_plan(args, info, models):
    root = Path(info["root"])
    remote = info["gate"]
    gate = Path(remote)
    selection = dict(models["reviewer"], pstack=dict(repo=gate.stem, builder=models["builder"], prose=models["prose"]))
    receipt = None
    if args.reuse_docs:
        receipt, selection["pstack"]["docs_sha256"] = docs_receipt(gate)
    raw = json.dumps(selection, sort_keys=True, separators=(",", ":"))
    active = info["status"] == "managed"
    home = gate.parent.parent
    binary = (home if active else release()[0]) / "no-mistakes"
    head = info["head"]
    branch = info["branch"]
    if binary.is_symlink() or binary.parent.is_symlink():
        raise ValueError("Refusing a linked trial build")
    context = [str(root), remote, branch, head, info.get("policy"), args.harness, args.builder, raw, str(binary)]
    if active:
        context.extend([args.endpoint, info["build"], managed().file_hash(home.parent / "manifest.json")])
    restrictions = None
    if args.coordinate:
        trial_home(gate)
        restrictions = coordinated_restrictions(args.coordinate)
        context.append(hashlib.sha256(restrictions).hexdigest())
    digest = hashlib.sha256(json.dumps(context).encode()).hexdigest()
    result = dict(route=info["status"], profiles=selection, builder_role=args.builder, branch=branch, head=head,
                  digest=digest, prepared=binary.is_file())
    if active:
        result.update(endpoint=args.endpoint, generation=info["generation"], policy=info["policy"],
                      publication=info["publication"],
                      same_model=models["same_model"])
    if restrictions:
        result.update(coordination=COORDINATION, combined_sha256=context[-1])
    if receipt is not None:
        result["documentation"] = receipt
    if binary.is_file():
        subprocess.run([binary, "pstack-check", raw], check=True)
    if args.accept is not None:
        if not branch or not head or args.accept != digest or not binary.is_file():
            raise ValueError("Check the selected build and confirm the current plan digest")
        result.update(binary=str(binary), arguments=["--pstack-profiles", raw])
        if active:
            result.update(environment={"NM_HOME": str(home)}, pending="Confirm branch custody and authorized endpoint.")
            result["arguments"].append("--no-publish-intent")
            if args.endpoint == "push":
                result["arguments"].extend(["--skip", "pr"])
        else:
            home = trial_home(gate)
        if restrictions:
            with tempfile.NamedTemporaryFile(dir=home, prefix="caller-", delete=False) as snapshot:
                snapshot.write(restrictions)
            result["arguments"].extend(["--caller-restrictions", snapshot.name])
    return result


def read(*argv):
    return subprocess.run(argv, check=True, capture_output=True, encoding="utf-8", timeout=15).stdout


def reviewer(arm):
    match = re.fullmatch(r"(claude|codex|copilot|grok|opencode|pi)/([A-Za-z0-9._][A-Za-z0-9._/-]{0,255})"
                         r"@(minimal|low|medium|high|xhigh|max)", arm or "")
    if not match:
        return None
    agent, model, effort = match.groups()
    parts = model.split("/")
    if agent in ("pi", "opencode") and len(parts) < 2:
        return None
    if any(part in ("", ".", "..") or part.startswith("-") for part in parts):
        return None
    return agent, model, effort


def field(text, name):
    values = re.findall(r"^" + re.escape(name) + r": ([^\n]+)$", text, re.M)
    if len(values) != 1:
        raise ValueError("missing or ambiguous branch field " + name.strip())
    value = values[0]
    return json.loads(value) if value.startswith('"') else value


SUCCESS = {"completed": "passed", "checks_passed": "checks-passed", "handed_off": "handed-off"}


def snapshot(text):
    if field(text, "schema") != "branch-publication.v1" or field(text, "inventory_complete") != "true":
        raise ValueError("unknown or incomplete branch inventory")
    if not re.search(r"^other_running_run_ids\[0\]:$", text, re.M):
        raise ValueError("another run may own the branch")
    scope = text.split("\ninventory_complete:", 1)[0]
    identity = field(scope, "  repository_id"), field(scope, "  branch")
    newest = field(text, "newest_run_id")
    if newest == "null" and re.search(r"^run: null$", text, re.M):
        return {}
    if text.count("\nrun:\n") != 1:
        raise ValueError("expected one selected run")
    selected = text.split("\nrun:\n")[1].split("\n  steps[")[0]
    result = {k: field(selected, "  " + k) for k in (
        "id", "repository_id", "branch", "status", "outcome", "head_sha", "reviewed_head_sha", "push_active")}
    if identity != (result["repository_id"], result["branch"]) or newest != result["id"]:
        raise ValueError("inconsistent branch inventory")
    if result["push_active"] != "false" or result["status"] not in (*SUCCESS, "failed", "cancelled"):
        raise ValueError("check branch custody before planning another review")
    return result


def plan(args):
    if "NO_MISTAKES_GATE" in os.environ or "PSTACK_GATEKEEPER_GATE" in os.environ:
        return dict(route="outer-run", reason="Stay within the assigned gate step.")
    if args.endpoint == "local":
        return dict(route="pstack", reason="Local work keeps the existing review.")
    info = pilot_repository(args.brief_gated)
    status = info["status"]
    if status == "host":
        return dict(route=status, reason=info["reason"])
    if status in ("conflict", "required") or info.get("route") == "hold":
        raise ValueError(info["reason"])
    if args.upstream_binary is not None and status != "upstream":
        raise ValueError("The checkout no longer identifies an upstream gate. Check readiness again.")
    if status == "managed":
        if args.endpoint not in ("push", "pr") or not args.harness or args.reviewer or args.coordinate or args.reuse_docs:
            raise ValueError("Managed review needs a push or pr endpoint and Anyharness roles without trial overrides.")
        models = model_preview(info, args)
        if "issue" in models:
            raise ValueError(models["issue"])
        default = info["policy"]["default_commit"]
        if not default:
            raise ValueError("Missing cached default branch for managed review")
        trusted = git("ls-tree", "--full-tree", default, "--", MODELS)
        local = Path(info["root"]) / MODELS
        if trusted or git("ls-tree", "--full-tree", "HEAD", "--", MODELS):
            if not trusted or not local.is_file() or git("hash-object", "--no-filters", str(local)) != trusted.split()[2]:
                raise ValueError("Project model selection differs from the cached default branch")
        return private_plan(args, info, models)
    if args.endpoint == "trial" or args.accept is not None or args.coordinate or args.reuse_docs:
        if status != "trial" or args.endpoint != "trial" or not args.harness or args.reviewer:
            raise ValueError("Private profiles require a trial gate, harness and builder, without reviewer flags.")
        models = model_preview(info, args)
        if "issue" in models:
            raise ValueError(models["issue"])
        return private_plan(args, info, models)
    if status == "off":
        return dict(route="pstack", reason=info["reason"])
    if status != "upstream":
        raise ValueError("A private trial cannot publish. Never delegate it to the host gate.")
    if not info["branch"] or not info["head"]:
        raise ValueError("Expected a checked out branch with a commit")
    return upstream_plan(args, info)


def upstream_binary(info):
    binary = shutil.which("no-mistakes")
    if not binary or not Path(binary).is_absolute():
        return None
    resolved = Path(binary).resolve()
    if resolved.stat().st_nlink != 1:
        return None
    parents = set(Path(binary).parents) | set(resolved.parents)
    if any(parent.samefile(root) for root in info["worktrees"] for parent in parents):
        return None
    adapter = managed()
    cache = resolved.parent.parent
    if (adapter.named(resolved, "pstack-gatekeeper") or adapter.named(resolved.parent, "pstack-nm")
            or adapter.same_path(cache, cache.parent.parent / "pstack" / "no-mistakes")):
        return None
    return binary


def supports_handoff(binary):
    required = {"reviewer", "reviewer-model", "reviewer-effort", "verification-plan",
                "caller-restrictions", "no-publish-intent", "intent-file", "skip"}
    try:
        flags = set(re.findall(r"^\s+--([a-z-]+)\s", read(binary, "help", "axi", "run"), re.M))
        return (required <= flags
                and "no-mistakes export --run" in read(binary, "help", "export")
                and re.search(r"^\s+--branch\s", read(binary, "help", "axi", "status"), re.M) is not None)
    except subprocess.CalledProcessError:
        return False


def upstream_plan(args, info):
    binary = upstream_binary(info)
    if not binary:
        raise ValueError("Expected the existing upstream CLI outside this project")
    if binary != args.upstream_binary:
        raise ValueError("Confirm the absolute upstream_binary from readiness and pass it unchanged with --upstream-binary.")
    selection = args.reviewer
    if args.harness:
        if args.reviewer:
            raise ValueError("Choose one reviewer source")
        models = model_preview(info, args)
        if "issue" in models:
            return dict(route="pstack", reason=models["issue"] + " Publishing stays gated.")
        arm = models["reviewer"]
        selection = "{agent}/{model}@{effort}".format(**arm)
    profile = reviewer(selection)
    if profile is None:
        return {"route": "pstack", "reason": "No single supported resolved reviewer. Publishing stays gated."}
    if not supports_handoff(binary):
        return {"route": "pstack", "reason": "CLI lacks review handoff support. Publishing stays gated."}
    branch = info["branch"]
    inventory = read(binary, "axi", "status", "--branch", branch)
    if re.search(r"^error:", inventory, re.M) or not re.search(r"^newest_run_id: ", inventory, re.M):
        raise ValueError("unreadable branch inventory")
    if not re.search(r"^schema:", inventory, re.M) or field(inventory, "schema") != "branch-publication.v1":
        return {"route": "pstack", "reason": "Unsupported branch inventory. Publishing stays gated."}
    scope = inventory.split("\ninventory_complete:", 1)[0]
    if field(scope, "  repository_id") != Path(info["gate"]).stem or field(scope, "  branch") != branch:
        raise ValueError("Inventory does not match this repository and branch")
    snapshot(inventory)
    agent, model, effort = profile
    options = ["--reviewer", agent, "--reviewer-model", model, "--reviewer-effort", effort, "--no-publish-intent"]
    if args.endpoint == "push":
        options.extend(["--skip", "pr"])
    return {"route": "gate-candidate", "binary": binary, "new_run_options": options,
            "required_files": ["--intent-file", "--verification-plan", "--caller-restrictions"],
            "pending": "Confirm authorization, branch_sync, reviewer pin and review coverage. No review credited."}


def metrics(data):
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ValueError("unsupported export schema")
    totals = {}
    for call in data["invocations"]:
        group = totals.setdefault(call["purpose"], {"calls": 0, "duration_ms": 0,
                                                   "delta_input_tokens": 0, "delta_output_tokens": 0})
        group["calls"] += 1
        for key in ("duration_ms", "delta_input_tokens", "delta_output_tokens"):
            value = call[key]
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("invalid invocation counter")
            if value is None:
                group[key] = None
            elif group[key] is not None:
                group[key] += value
    return {"run": data["run"]["id"], "by_purpose": totals,
            "carried": {step["name"]: step["carried_from"] for step in data["steps"] if step["carried_from"]}}


def docs_repair(args, data, reviewed):
    """A private pilot for one recovered README correction. The operator attests to reader independence."""
    run = data["run"]
    repo = run["repo_id"]
    home = Path(os.environ.get("NM_HOME", ""))
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", reviewed):
        raise ValueError("Expected a full reviewed commit")
    if (not home.is_absolute() or home.name != "pstack-nm-trial" or home.is_symlink()
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", repo) or not re.fullmatch(r"[a-zA-Z0-9_-]+", run["id"])):
        raise ValueError("Expected a private trial repository with NM_HOME ending in pstack-nm-trial")
    gate = home.resolve() / "repos" / (repo + ".git")
    receipt = home.resolve() / "pstack-repairs" / (repo + ".json")
    if (receipt.resolve() != receipt or not receipt.is_file() or receipt.stat().st_size > 65536
            or gate.resolve() != gate or not gate.is_dir()):
        raise ValueError("Missing or invalid private documentation repair evidence")
    evidence = json.loads(receipt.read_text(encoding="utf-8"))
    expected = dict(schema="pstack-repair.v1", repo=repo, run=run["id"], branch=run["branch"],
                    base=args.base, reviewed=reviewed, head=args.head, paths=["README.md"],
                    verdict="pass", usage="reader-only", exceptions="none")
    if any(evidence[k] != v for k, v in expected.items()):
        raise ValueError("Repair scope, verdict or exceptions do not match")
    reader = reviewer(evidence["reader"])
    if not reader or any(not isinstance(evidence[k], str) or not evidence[k].strip()
                         for k in ("search", "examples", "reader_session")):
        raise ValueError("Expected independent reader, stale-claim search and examples")
    steps = [step for step in data["steps"] if step["name"] in ("review", "test", "document", "lint")]
    if ([step["name"] for step in steps] != ["review", "test", "document", "lint"]
            or any(step["status"] != "completed" or step["carried_from"] is not None
                   or step["exit_code"] != 0 or len(step["rounds"]) != 1
                   or step["rounds"][0]["trigger"] != "initial" or step["rounds"][0]["gate"]["action"] is not None
                   for step in steps)):
        raise ValueError("Expected one clean Review, Test, Document and Lint sequence")
    calls = data["invocations"]
    if ([(c["step_name"], c["purpose"]) for c in calls] != [(k, k) for k in ("review", "test", "document")]
            or any(c["exit_status"] != "ok" or c["round"] != 1 or not c["model"] or not c["agent"]
                   or c["id"] == evidence["reader_session"] for c in calls)
            or evidence["document_invocation"] != calls[-1]["id"]
            or reader[:2] == (calls[-1]["agent"], calls[-1]["model"])):
        raise ValueError("Expected a separate reader and one successful Document invocation")

    def git(*args):
        return read("git", "--no-replace-objects", *args)

    remote = git("remote", "get-url", "--push", "--all", "no-mistakes").splitlines()
    if (len(remote) != 1 or not Path(remote[0]).is_absolute() or not managed().same_path(Path(remote[0]).resolve(), gate)
            or git("symbolic-ref", "--short", "HEAD").strip() != run["branch"]
            or git("rev-parse", "HEAD").strip() != args.head
            or git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none")
            or git("--git-dir=" + str(gate), "rev-parse", "--verify",
                   "refs/no-mistakes/recover/" + run["id"]).strip() != args.head):
        raise ValueError("Expected the clean, recovered branch in the selected repository")
    if (run["submitted_head_sha"] != reviewed or reviewed == args.base
            or git("merge-base", args.base, reviewed).strip() != args.base
            or git("show", "-s", "--format=%P", args.head).strip() != reviewed
            or not git("show", "-s", "--format=%s", args.head).startswith("no-mistakes(document): ")):
        raise ValueError("Expected a single Document commit on the reviewed code")
    delta = git("diff-tree", "--no-commit-id", "-r", "--no-renames", "--ignore-submodules=none", "--raw", "-z", reviewed, args.head)
    if not re.fullmatch(r":100644 100644 [0-9a-f]+ [0-9a-f]+ M\x00README\.md\x00", delta):
        raise ValueError("Only an existing non-executable README.md may change")
    for revision in (reviewed, args.head):
        text = git("cat-file", "blob", revision + ":README.md")
        if not text.strip() or "\x00" in text:
            raise ValueError("Expected a plain text guide")
    return expected | {k: evidence[k] for k in ("reader", "reader_session", "search", "examples", "document_invocation")}


def inspect(args, data):
    report = metrics(data)
    current = snapshot(args.snapshot.read_text(encoding="utf-8"))
    run = data["run"]
    if not current or (current["id"], current["repository_id"], current["branch"], current["status"]) != (
            run["id"], run["repo_id"], run["branch"], run["status"]):
        raise ValueError("export does not match the newest branch run")
    skipped = {step["name"] for step in data["steps"] if step["status"] == "skipped"}
    branch_only = (run["status"] == "completed" and current["outcome"] == "passed-with-skips"
                   and skipped == {"pr", "ci"})
    if not branch_only and (run["status"] not in SUCCESS or current["outcome"] != SUCCESS[run["status"]]):
        raise ValueError("run needs separate inspection for exceptions or incomplete work")
    reviews = [step for step in data["steps"] if step["name"] == "review"]
    if len(reviews) != 1 or reviews[0]["status"] != "completed":
        raise ValueError("expected one completed Review")
    step = reviews[0]
    if step["carried_from"] is not None:
        raise ValueError("inspect the source of the carried Review before reuse")
    rounds = step["rounds"]
    reviewed = rounds[-1]["reviewed_head_sha"] if rounds else None
    repair = reviewed != args.head and args.docs_repair
    if not reviewed or (reviewed != args.head and not repair):
        raise ValueError("latest Review round does not cover this head")
    # On a new branch the old ref is zero. Only the gate can supply the actual comparison base.
    base = run["base_sha"]
    comparison = rounds[-1].get("review_base_sha")
    if base == "0" * len(args.base):
        base = comparison
    if (base != args.base or (comparison is not None and comparison != args.base)
            or (run["head_sha"], current["head_sha"], current["reviewed_head_sha"]) != (args.head, args.head, reviewed)):
        raise ValueError("base, head or durable Review approval does not match")
    profile = reviewer(args.reviewer)
    calls = [c for c in data["invocations"] if c["step_name"] == "review"
             and c["purpose"] in ("review", "review-coverage") and c["exit_status"] == "ok"]
    if not any(c["purpose"] == "review" for c in calls):
        raise ValueError("missing successful Review invocation")
    if not any(c["round"] == rounds[-1]["round"] for c in calls):
        raise ValueError("missing reviewer for the latest round")
    if not profile or any((c["agent"], c["model"]) != profile[:2] for c in calls):
        raise ValueError("reviewer harness or model does not match")
    report.update(review="matching-records", outcome=current["outcome"], skipped=sorted(skipped), pending=[
        "Verify the full reviewer_profile including effort and independence from the builder.",
        "Check paths, findings and the playbook brief against Review logs.",
        "Check Test exceptions and summaries separately. This report grants no publishing or merge authority."])
    if repair:
        if (run["status"] != "completed" or current["outcome"] != "passed"
                or skipped != {"push", "pr", "ci"} or comparison != args.base):
            raise ValueError("Documentation pilot requires a passed local run with a recorded base")
        report.update(review="code-plus-docs", repair=docs_repair(args, data, reviewed))
        report["pending"].append("Confirm operator evidence and reader independence. Code Review covers only the parent.")
    return report


def sha(value):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) or not value.strip("0"):
        raise argparse.ArgumentTypeError("expected a full commit SHA")
    return value


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("build-status", help="Check the private build cache outside a checkout.")
    setup = subs.add_parser("prepare", allow_abbrev=False,
                            help="Install the pinned Apple silicon, Linux ARM64 or Linux x86-64 release, "
                                 "or elsewhere build and cache the private binary.")
    setup.add_argument("--prebuilt", type=Path, metavar="PATH",
                       help="Install a local copy of the pinned release without downloading.")
    lifecycle = ("activate", "upgrade", "rollback", "deactivate")
    for action in lifecycle:
        operation = subs.add_parser(action, allow_abbrev=False, help="Preview or confirm this checkout's " + action)
        operation.add_argument("--accept", metavar="DIGEST", help="Apply this exact reviewed preview.")
    audit = subs.add_parser("readiness", allow_abbrev=False, help="Check this repository without contacting a gate or fetching.")
    preview = subs.add_parser("plan", allow_abbrev=False, help="Select one review route. No run starts.")
    for command in (audit, preview):
        command.add_argument("--launcher", type=Path, help="Absolute path to the trusted trial launcher. No publication.")
        command.add_argument("--brief-gated", action="store_true")
        command.add_argument("--harness", choices=HARNESS)
        command.add_argument("--provider", choices=tuple(PROVIDERS.values()))
        command.add_argument("--parent", help="Launching session model@effort for inheritance.")
        command.add_argument("--builder", choices=("feature", "refactoring", "bug-fix", "perf-issue", "hillclimb", "default"))
    preview.add_argument("--endpoint", choices=("local", "push", "pr", "trial"), default="trial")
    preview.add_argument("--upstream-binary", help="Confirmed absolute no-mistakes path from readiness for upstream plans.")
    preview.add_argument("--reviewer", help="Upstream only. One explicit provider/model@effort.")
    preview.add_argument("--coordinate", type=Path, metavar="CALLER_RESTRICTIONS",
                         help="Append step responsibilities to existing restrictions. Acceptance writes a private copy.")
    preview.add_argument("--reuse-docs", action="store_true",
                         help="Consider the operator's NM_HOME/pstack-docs/<repo>.json for this run.")
    preview.add_argument("--accept", help="Return arguments for this reviewed plan digest.")
    measure = subs.add_parser("measure", help="Summarize invocation costs.")
    sub = subs.add_parser("inspect", help="Compare the newest branch Review with the expected revision.")
    for command in (measure, sub):
        command.add_argument("export", help="Saved no-mistakes export --run ID --json, or - for stdin.")
    sub.add_argument("--snapshot", required=True, type=Path, help="Saved axi status --branch output.")
    sub.add_argument("--head", required=True, type=sha)
    sub.add_argument("--base", required=True, type=sha)
    sub.add_argument("--reviewer", required=True)
    sub.add_argument("--docs-repair", action="store_true",
                     help="Check a recovered README edit against NM_HOME/pstack-repairs/<repo>.json in a local trial.")
    args = parser.parse_args()
    try:
        if args.command in ("readiness", "plan"):
            if bool(args.harness) != bool(args.builder) or (not args.harness and (args.parent or args.provider)):
                raise ValueError("Supply --harness and --builder together for a model preview.")
        if args.command == "build-status":
            build = build_status()
            result = dict(private_build=build, offer=wrapper_offer(build))
        elif args.command == "prepare":
            if "NO_MISTAKES_GATE" in os.environ or "PSTACK_GATEKEEPER_GATE" in os.environ:
                raise ValueError("Do not prepare a trial inside a validation step")
            result = dict(binary=str(install(args.prebuilt)), revision=REV)
        elif args.command in lifecycle:
            directory, url, _ = release()
            attribution = notices() if url and args.command in ("activate", "upgrade") else None
            result = managed().switch(args.command, args.accept, pilot_repository, git, directory / "no-mistakes", REV,
                                      notices=attribution)
        elif args.command in ("readiness", "plan") and args.launcher:
            if args.command == "plan" and args.upstream_binary is not None:
                raise ValueError("Choose only one gate. A trial launcher cannot plan upstream publication.")
            result = launcher_status(args)
            if args.command == "plan":
                result.update(route="hold", reason="Disposable trials cannot publish. " + result["reason"])
        elif args.command == "readiness":
            result = readiness(args)
        elif args.command == "plan":
            result = plan(args)
        else:
            data = json.loads(sys.stdin.read() if args.export == "-" else Path(args.export).read_text(encoding="utf-8"))
            result = metrics(data) if args.command == "measure" else inspect(args, data)
    except (OSError, EOFError, tarfile.TarError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            AttributeError, IndexError) as error:
        print(json.dumps({"route": "hold", "reason": str(error)}))
        return 2
    print(json.dumps(result, indent=2))
    return 2 if args.command == "plan" and result.get("route") == "hold" else 0


if __name__ == "__main__":
    sys.exit(main())
