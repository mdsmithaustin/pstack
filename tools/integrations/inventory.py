"""Inventory the reviewed inputs to PStack's optional integrations."""
import argparse
import ast
import base64
import binascii
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pyyaml import NodeLoader
from pyyaml.error import YAMLError
from pyyaml.nodes import MappingNode, ScalarNode, SequenceNode
sys.path.pop(0)

ROOT = Path(__file__).resolve().parents[2]
GATE = "pstack-gatekeeper"
WORKSHOP = "pstack-workshop"
GATE_SKILL = "skills/poteto-mode"
WORKSHOP_SKILL = "skills/workshop"
WRAPPER = GATE_SKILL + "/scripts/no-mistakes.py"
GATE_RECIPE = "tools/integrations/gate.py"
GATE_CHECKER = "skills/gatekeeper/scripts/check-references.py"
REBUILD = "tools/rebuild_workshop.py"
WORKSHOP_PATCH = "tools/workshop.patch"
REFERENCE = "tools/rebuild_workshop_inputs.json"
PARSER_DIR = "tools/integrations/pyyaml"
REQUIRED_PARSER_FILES = (
    "__init__.py", "composer.py", "error.py", "events.py", "nodes.py", "parser.py",
    "reader.py", "resolver.py", "scanner.py", "tokens.py", "LICENSE",
)
SHA256_PATTERN = r"[0-9a-f]{64}"
WORKSHOP_DIR = WORKSHOP_SKILL + "/scripts/workshop"
WORKSHOP_LOCK = WORKSHOP_DIR + "/package-lock.json"
REQUIRED_WORKSHOP_FILES = {
    "app.jsx", "Architecture.jsx", "Brief.jsx", "Canvas.jsx", "Comparison.jsx", "Delivery.jsx",
    "Exchange.jsx", "Experiment.jsx", "Flow.jsx", "FocusedGrill.jsx", "FrameChange.jsx", "FrameReview.jsx",
    "Ideas.jsx", "Interview.jsx", "Labs.jsx", "LiveMap.jsx", "NativeExchange.jsx", "Poll.jsx",
    "ReturnReview.jsx", "StartingPoint.jsx", "Writer.jsx", "bridge.mjs", "brief.mjs", "build.mjs",
    "compare.mjs", "delivery.mjs", "experiment.mjs", "fields.mjs", "figma-canvas.mjs", "figma-client.mjs",
    "figma-content.mjs", "figma.mjs", "focused.mjs", "grilling.mjs", "host.mjs", "ideas.mjs",
    "illustrations.mjs", "investigation.mjs", "model.mjs", "modules.mjs", "native-figma.mjs",
    "palette.mjs", "patches.mjs", "player.mjs", "policy.mjs", "polls.mjs", "rebase.mjs", "reconcile.mjs",
    "recovery.mjs", "responder.mjs", "scenario.mjs", "sections.mjs", "sequence.mjs", "session.mjs",
    "simulation.mjs", "snapshots.mjs", "subjects.mjs", "walkthrough.mjs", "brief.css", "canvas.css",
    "comparison.css", "ideas.css", "style.css", "walkthrough.css", "example.json", "package.json",
    "package-lock.json", "NOTICE.txt",
}
TEST_LOCK = "tests/workshop/package-lock.json"
NPM_TARGETS = {
    "@esbuild/linux-x64": {"os": "linux", "cpu": "x64", "libc": "glibc"},
    "@esbuild/darwin-arm64": {"os": "darwin", "cpu": "arm64", "libc": None},
}
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"
WORKSHOP_DEPENDENCIES = {
    "@openuidev/react-lang", "@toon-format/toon", "esbuild", "jsep", "lavish-axi", "mermaid",
    "prosemirror-commands", "prosemirror-history", "prosemirror-inputrules", "prosemirror-keymap",
    "prosemirror-markdown", "prosemirror-schema-list", "prosemirror-state", "prosemirror-view",
    "react", "react-dom", "zod",
}
CI = ".github/workflows/integration-build.yml"
TOOLCHAIN = "tools/integrations/toolchain-lock.json"
SCHEMA_VERSION = 1
PRODUCTS = {
    GATE: {"name": "PStack Gatekeeper", "upstream": "kunchenguid/no-mistakes"},
    WORKSHOP: {"name": "PStack Workshop", "upstream": "kunchenguid/lavish-axi"},
}
METADATA = {
    GATE: GATE_SKILL + "/scripts/no-mistakes/build-inputs.json",
    WORKSHOP: WORKSHOP_SKILL + "/scripts/build-inputs.json",
}
GENERATED = {"build-inputs.json", "releases.json"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def tracked_files(root):
    raw = subprocess.check_output(["git", "ls-files", "-z", "--cached"], cwd=root)
    return {path for path in raw.decode("utf-8").split("\0") if path}


def file_hashes(root, tracked, required=(), directories=()):
    missing = set(required) - tracked
    if missing:
        raise ValueError(f"Missing tracked inputs: {sorted(missing)}")
    selected = set(required)
    for directory in directories:
        matches = {path for path in tracked if path.startswith(directory + "/")
                   and Path(path).name not in GENERATED}
        if not matches:
            raise ValueError(f"Missing tracked inputs under {directory}")
        selected.update(matches)
    hashes = {}
    for path in sorted(selected):
        file = root / path
        if not file.is_file() or file.is_symlink() or file.resolve() != file.absolute():
            raise ValueError(f"Expected a regular tracked input: {path}")
        hashes[path] = sha256(file.read_bytes())
    return hashes


def match_pin(root, file, pattern):
    matches = re.findall(pattern, (root / file).read_text(), re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"Expected one pin in {file}: {pattern}")
    return matches[0]


class PlainNumber(str):
    """An unquoted decimal cannot pin a Python minor version."""


def decode_workflow(root):
    decoded = {}

    def decode(node):
        if isinstance(node, ScalarNode):
            if node.tag is None and node.style is None and re.fullmatch(r"[0-9]+[.][0-9]+", node.value):
                return PlainNumber(node.value)
            if node.tag not in (None, "tag:yaml.org,2002:str"):
                raise ValueError(f"Expected text in {CI}: {node.tag}")
            return node.value
        if node in decoded:
            if decoded[node] is None:
                raise ValueError(f"Recursive alias in {CI}")
            return decoded[node]
        decoded[node] = None
        if isinstance(node, SequenceNode):
            result = [decode(item) for item in node.value]
        else:
            result = {}
            for key, value in node.value:
                if not isinstance(key, ScalarNode):
                    raise ValueError(f"Expected a scalar workflow key in {CI}")
                if key.value in result:
                    raise ValueError(f"Expected one pin per workflow key in {CI}: {key.value}")
                result[key.value] = decode(value)
        decoded[node] = result
        return result

    try:
        document = NodeLoader((root / CI).read_bytes()).get_single_node()
        if not isinstance(document, MappingNode):
            raise ValueError(f"Expected a workflow mapping in {CI}")
        return decode(document)
    except (YAMLError, RecursionError) as error:
        raise ValueError(f"Invalid YAML in {CI}: {error}") from error


def workflow_pins(root):
    jobs = decode_workflow(root)["jobs"].values()
    runners = [job["runs-on"] for job in jobs if "runs-on" in job]
    if runners != ["ubuntu-24.04"]:
        raise ValueError(f"Unreviewed OS baseline in {CI}: {runners}")
    steps = [step for job in jobs for key, value in job.items() if key.lower() == "steps" for step in value]
    actions = {}
    for item in (*jobs, *steps):
        for key, ref in item.items():
            if key.lower() != "uses":
                continue
            if not isinstance(ref, str):
                raise ValueError(f"Expected full commit in {CI}")
            if ref.startswith("./"):
                continue
            name, _, commit = ref.partition("@")
            parts = name.split("/", 2)
            parts[:2] = [part.lower() for part in parts[:2]]
            name = "/".join(parts)
            actions.setdefault(name, []).append((commit, item))
    for name in ("actions/checkout", "actions/upload-artifact", "actions/setup-python",
                 "actions/setup-go", "actions/setup-node"):
        if len(actions.get(name, ())) != 1:
            raise ValueError(f"Expected one pin for {name} in {CI}")
    for name, entries in actions.items():
        if not name or not all(re.fullmatch(r"[0-9a-f]{40}", commit) for commit, _ in entries):
            raise ValueError(f"Expected full commit for {name} in {CI}")
    versions = {}
    for tool in ("python", "go", "node"):
        _, step = actions[f"actions/setup-{tool}"][0]
        inputs = step.get("with")
        key = f"{tool}-version"
        if not isinstance(inputs, dict) or step not in steps:
            raise ValueError(f"Expected one pin for {key} in {CI}")
        pins = [field for field in inputs if field.lower() in (key, key + "-file")]
        pattern = rf"{NUMBER}\.{NUMBER}(?:\.{NUMBER})?" if tool == "python" else VERSION
        if pins != [key] or type(inputs[key]) is not str or not re.fullmatch(pattern, inputs[key]):
            raise ValueError(f"Expected one pin for {key} in {CI}")
        versions[tool] = inputs[key]
    command = r"npm exec --yes --package=(\S+) -- python3 -m unittest -v tests/skills/gatekeeper/test_install\.py"
    installers = [match[1] for step in steps if isinstance(run := step.get("run"), str)
                  and (match := re.fullmatch(command, run))]
    if len(installers) != 1:
        raise ValueError(f"Expected one pin for the selective installer in {CI}")
    return runners[0], versions, installers[0]


def literal_assignments(root, path, names):
    tree = ast.parse((root / path).read_text())
    pins = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names:
                    if target.id in pins:
                        raise ValueError(f"Duplicate pin in {path}: {target.id}")
                    pins[target.id] = ast.literal_eval(node.value)
    return pins


def literal_pins(root, path, patterns):
    pins = literal_assignments(root, path, patterns)
    for name, pattern in patterns.items():
        if not isinstance(pins.get(name), str) or not re.fullmatch(pattern, pins[name]):
            raise ValueError(f"Invalid pin in {path}: {name}")
    return pins


def gate_source(root):
    pins = literal_pins(root, WRAPPER, {"REV": r"[0-9a-f]{40}", "SHA256": SHA256_PATTERN})
    return {"revision": pins["REV"], "sha256": pins["SHA256"],
            "url": f"https://codeload.github.com/{PRODUCTS[GATE]['upstream']}/tar.gz/{pins['REV']}"}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key: {key}")
        result[key] = value
    return result


def satisfies(version, spec):
    if not re.fullmatch(VERSION, version):
        return False
    actual = tuple(map(int, version.split(".")))
    matches = False
    for alternative in spec.split("||"):
        term = alternative.strip()
        if term == "*":
            valid = True
        elif re.fullmatch(NUMBER, term):
            valid = actual[0] == int(term)
        elif re.fullmatch(VERSION, term):
            valid = version == term
        elif re.fullmatch(rf"[~^]{VERSION}", term):
            lower = tuple(map(int, term[1:].split(".")))
            width = 2
            if term[0] == "^":
                width = next((i for i, part in enumerate(lower, 1) if part), 3)
            valid = actual >= lower and actual[:width] == lower[:width]
        elif bounds := re.fullmatch(rf">=\s*({VERSION})(?:\s+<\s*({VERSION}))?", term):
            lower, upper = bounds.groups()
            valid = actual >= tuple(map(int, lower.split(".")))
            if upper:
                valid = valid and actual < tuple(map(int, upper.split(".")))
        elif bounds := re.fullmatch(rf">=\s*({NUMBER})\s+<=\s*({NUMBER})", term):
            valid = int(bounds[1]) <= actual[0] <= int(bounds[2])
        else:
            raise ValueError(f"Unsupported npm range: {spec}")
        matches |= valid
    return matches


def check_integrity(integrity, source):
    if not isinstance(integrity, str):
        raise ValueError(f"Invalid integrity: {source}")
    try:
        digest = base64.b64decode(integrity.removeprefix("sha512-"), validate=True)
    except binascii.Error as error:
        raise ValueError(f"Invalid integrity: {source}") from error
    if len(digest) != 64 or integrity != "sha512-" + base64.b64encode(digest).decode("ascii"):
        raise ValueError(f"Expected SHA-512 integrity: {source}")


def supports_platform(package, target):
    for field, value in target.items():
        if field not in package:
            continue
        choices = package[field]
        if isinstance(choices, str):
            choices = [choices]
        if value is None or not isinstance(choices, list) or not all(isinstance(c, str) for c in choices):
            return False
        if "!" + value in choices:
            return False
        allowed = [c for c in choices if not c.startswith("!")]
        if allowed and choices != ["any"] and value not in allowed:
            return False
    return True


def npm_lock(root, path, group_name, required):
    shrinkwrap = Path(path).with_name("npm-shrinkwrap.json")
    if (root / shrinkwrap).exists():
        raise ValueError(f"Remove {shrinkwrap}: npm selects it before {path}")
    lock = json.loads((root / path).read_text(), object_pairs_hook=unique_object)
    manifest = json.loads((root / Path(path).with_name("package.json")).read_text(), object_pairs_hook=unique_object)
    missing = required.difference(manifest.get(group_name, {}))
    if missing:
        raise ValueError(f"Missing direct pins in {path}: {sorted(missing)}")
    if lock.get("lockfileVersion") != 3 or not isinstance(lock.get("packages"), dict):
        raise ValueError(f"Expected npm lockfile v3: {path}")
    packages = lock["packages"]
    if path == WORKSHOP_LOCK or "engines" in manifest or "engines" in packages[""]:
        engines = manifest.get("engines")
        if engines != packages[""].get("engines"):
            raise ValueError(f"Manifest and lock disagree: {path} engines")
        if engines != {"node": ">=22"}:
            raise ValueError(f"Expected reviewed Node engines in {path}")
    project_overrides = manifest.get("overrides", {})
    if not isinstance(project_overrides, dict):
        raise ValueError(f"Invalid overrides in {path}")
    if path == WORKSHOP_LOCK and "cross-spawn" not in project_overrides.get("lavish-axi", {}):
        raise ValueError("Missing cross-spawn override for lavish-axi")
    for owner, pins in project_overrides.items():
        owner_package = packages.get("node_modules/" + owner)
        if not isinstance(owner_package, dict):
            raise ValueError(f"Expected exact locked version: {owner} in {path}")
        dependencies = owner_package.get("dependencies", {})
        if not isinstance(pins, dict) or not pins:
            raise ValueError(f"Expected exact overrides for {owner} in {path}")
        for dependency, pin in pins.items():
            if dependency not in dependencies or not isinstance(pin, str) or not re.fullmatch(VERSION, pin):
                raise ValueError(f"Expected exact override for {dependency} in {path}")
    for source in (manifest, packages[""]):
        direct = set(source.get("dependencies", {})) | set(source.get("devDependencies", {}))
        direct.update(source.get("peerDependencies", {}))
        conflicts = direct.intersection(source.get("optionalDependencies", {}))
        if conflicts:
            raise ValueError(f"Optional declarations override direct pins in {path}: {sorted(conflicts)}")
    for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        declared = manifest.get(group, {})
        if not isinstance(declared, dict) or packages[""].get(group, {}) != declared:
            raise ValueError(f"Manifest and lock disagree: {path} {group}")
        for name, version in declared.items():
            pinned = packages.get("node_modules/" + name)
            if (not isinstance(version, str) or not re.fullmatch(VERSION, version)
                    or not isinstance(pinned, dict) or pinned.get("version") != version):
                raise ValueError(f"Expected exact locked version: {name} in {path}")
    peer_metadata = manifest.get("peerDependenciesMeta", {})
    locked_metadata = packages[""].get("peerDependenciesMeta", {})
    if not isinstance(peer_metadata, dict) or canonical(locked_metadata) != canonical(peer_metadata):
        raise ValueError(f"Manifest and lock disagree: {path} peerDependenciesMeta")
    required_root = set(manifest.get("dependencies", {})) | set(manifest.get("devDependencies", {}))
    for name in manifest.get("peerDependencies", {}):
        metadata = peer_metadata.get(name)
        if not isinstance(metadata, dict) or metadata.get("optional") is not True:
            required_root.add(name)
    required_edges = {"": {"node_modules/" + name for name in required_root}}
    for name, package in sorted(packages.items()):
        if not name:
            continue
        parent = name.rpartition("node_modules/")[0]
        overrides = project_overrides.get(name.removeprefix("node_modules/"), {})
        optional = package.get("optionalDependencies", {})
        dependencies = package.get("dependencies", {}) | optional
        required_edges[name] = set()
        if name == "node_modules/esbuild":
            for binary in NPM_TARGETS:
                pin = optional.get(binary)
                if pin != package["version"] or overrides.get(binary, pin) != pin:
                    raise ValueError(f"Expected exact esbuild pin for {binary} in {path}")
        for peers, declarations in ((False, dependencies), (True, package.get("peerDependencies", {}))):
            for dependency, spec in declarations.items():
                prefix = parent if peers else name + "/"
                while prefix and prefix + "node_modules/" + dependency not in packages:
                    prefix = prefix.rpartition("node_modules/")[0]
                resolved = prefix + "node_modules/" + dependency
                pinned = packages.get(resolved)
                optional_peer = peers and package.get("peerDependenciesMeta", {}).get(dependency, {}).get("optional") is True
                if pinned is None and optional_peer:
                    continue
                spec = overrides.get(dependency, spec)
                if pinned is None or not satisfies(pinned.get("version", ""), spec):
                    raise ValueError(f"Unresolved {dependency} for {name} in {path}")
                if dependency not in optional and not optional_peer:
                    required_edges[name].add(resolved)
                if dependency in NPM_TARGETS:
                    target = NPM_TARGETS[dependency]
                    if (pinned.get("os") != [target["os"]] or pinned.get("cpu") != [target["cpu"]]
                            or not supports_platform(pinned, target)):
                        raise ValueError(f"Invalid esbuild platform for {dependency} in {path}")
    pending = [""]
    checked = set()
    while pending:
        name = pending.pop()
        if name in checked:
            continue
        checked.add(name)
        package = packages[name] if name else manifest
        for target in NPM_TARGETS.values():
            if not supports_platform(package, target):
                raise ValueError(f"Incompatible platform for {name or 'root'} on {target['os']}-{target['cpu']} in {path}")
        pending.extend(sorted(required_edges[name]))
    tarballs = {}
    for name, package in sorted(packages.items()):
        if not name:
            continue
        parts = ("/" + name).split("/node_modules/")
        if parts[0] or any(not re.fullmatch(r"(?:@[\w-][\w.-]*/)?[\w-][\w.-]*", part) for part in parts[1:]):
            raise ValueError(f"Invalid npm package path: {name}")
        package_name = parts[-1]
        basename = package_name.rsplit("/", 1)[-1]
        version = package.get("version", "")
        resolved = package.get("resolved", "")
        integrity = package.get("integrity", "")
        expected = f"https://registry.npmjs.org/{package_name}/-/{basename}-{version}.tgz"
        if not re.fullmatch(VERSION, version) or resolved != expected:
            raise ValueError(f"Expected exact registry tarball: {path} {name}")
        check_integrity(integrity, f"{path} {name}")
        tarballs[name] = {"version": version, "url": resolved, "integrity": integrity}
    return manifest, tarballs


def documents_test_prerequisites(root, tracked):
    path = root / "CONTRIBUTING.md"
    if path.name not in tracked or path.is_symlink() or not path.is_file():
        return False
    visible = re.sub(r"<!--.*?(?:-->|\Z)", "", path.read_text(errors="replace"), flags=re.DOTALL)
    for block in re.split(r"\n\s*\n", visible):
        paragraph = " ".join(block.split())
        if (re.search(r"\btest tier\b", paragraph, re.IGNORECASE)
                and {"Git", "Python"} <= set(re.findall(r"\w+", paragraph))
                and "tools/integrations/README.md" in re.findall(r"\[[^]]+\]\(([^)]+)\)", paragraph)):
            return True
    return False


def inventory(root):
    tracked = tracked_files(root)
    lock = json.loads((root / TOOLCHAIN).read_text(), object_pairs_hook=unique_object)
    schema = lock.get("schema_version")
    if type(schema) is not int or schema != SCHEMA_VERSION:
        raise ValueError("Unsupported toolchain lock schema")
    runner, versions, selective = workflow_pins(root)
    baselines = {"linux-amd64": runner, "darwin-arm64": None}
    python, go, node = versions["python"], versions["go"], versions["node"]
    probe = literal_pins(root, "tools/probe-subagent-install.py", {"INSTALLER": "skills@" + VERSION})
    if selective != probe["INSTALLER"]:
        raise ValueError("Selective Gatekeeper installer must match the pinned skills installer")
    installer = selective.removeprefix("skills@")
    tlc_digest, tlc_version = match_pin(root, "skills/statechart/scripts/run.ts",
                                       r'checksum=sha256:([0-9a-f]{64})\]@([^"]+)"')
    if not re.fullmatch(r"\d+\.\d+\.\d+", tlc_version):
        raise ValueError("Expected exact TLC version")
    java = match_pin(root, "skills/statechart/scripts/run.ts", r'^const JAVA_TOOL = "java@temurin-(\d+)";$')
    recipe_files = ("tools/rebase_integrations.py",)
    gate_files = file_hashes(root, tracked, recipe_files + (GATE_RECIPE, WRAPPER,
                                            "tools/integrations/candidate-wrapper.patch",
                                            "tools/integrations/gatekeeper.patch",
                                            "tools/integrations/gatekeeper/package-gatekeeper.py",
                                            "tools/integrations/gatekeeper/bin/pstack-gatekeeper",
                                            "tools/integrations/gatekeeper/isolate.py",
                                            "tools/integrations/gatekeeper/publication.patch",
                                            "tools/integrations/gatekeeper/storage.patch",
                                            "tools/integrations/gatekeeper/policy.patch",
                                            "tools/integrations/gatekeeper/wrapper.patch",
                                            "tests/tools/integrations/gatekeeper/fixtures.patch",
                                            "tests/tools/integrations/gatekeeper/policy-test.patch",
                                            WRAPPER.removesuffix(".py") + "/anyharness.patch",
                                            WRAPPER.removesuffix(".py") + "/managed.py",
                                            WRAPPER.removesuffix(".py") + "/LICENSE"),
                             (WRAPPER.removesuffix(".py"),))
    retained_go = literal_pins(root, GATE_RECIPE, {"GO": "go" + VERSION})["GO"]
    copied_files = tuple(path for path in tracked if Path(path).parent.as_posix() == WORKSHOP_DIR
                         and Path(path).suffix in (".jsx", ".css", ".mjs", ".json", ".txt")
                         and Path(path).name not in GENERATED)
    required_files = tuple(f"{WORKSHOP_DIR}/{name}" for name in REQUIRED_WORKSHOP_FILES)
    workshop_files = file_hashes(root, tracked, recipe_files + copied_files + required_files + (
        WORKSHOP_SKILL + "/scripts/workshop.mjs", WORKSHOP_SKILL + "/references/grilling.md"))
    common = ("tools/rebase_integrations.py", CI, "tools/probe-subagent-install.py", TOOLCHAIN,
              "tools/test_rebase_integrations.py", "tools/test_integration_ci.py", "tools/test_integration_inventory.py",
              "tools/check_external_pins.py", "tools/skill-scan/scan.py",
              "tools/integrations/inventory.py", "agents/poteto-agent.md", "agents/comment-sicko.md",
              WRAPPER, GATE_SKILL + "/scripts/gate-review.py", GATE_SKILL + "/scripts/figma.mjs",
              GATE_SKILL + "/scripts/operator-request.py", GATE_SKILL + "/scripts/subagents.py",
              GATE_SKILL + "/references/subagents/roles.json", GATE_SKILL + "/references/subagents/effort-delegate.md")
    common += tuple(path for path in tracked if re.fullmatch(r"skills/[^/]+/SKILL\.md", path))
    common += tuple(f"{PARSER_DIR}/{name}" for name in REQUIRED_PARSER_FILES)
    common_dirs = (PARSER_DIR, "skills/anyharness",
                    WORKSHOP_SKILL, WRAPPER.removesuffix(".py"), GATE_SKILL + "/scripts/figma")
    workshop_evidence = file_hashes(root, tracked, common + (
        REBUILD, REFERENCE, WORKSHOP_PATCH, "tools/test_rebuild_workshop.py",
        "tools/workshop-pins.js", "tools/workshop-chrome.js", "tools/trial_workshop.py",
        "tools/ci-tlc.sh", "skills/statechart/scripts/run.ts", TEST_LOCK, "tests/workshop/package.json"),
        common_dirs + ("tests/workshop",))
    manifest, workshop_tarballs = npm_lock(root, WORKSHOP_LOCK, "dependencies", WORKSHOP_DEPENDENCIES)
    test_manifest, test_tarballs = npm_lock(root, TEST_LOCK, "devDependencies", {"playwright"})
    archive_urls = {}
    archive_digests = {}
    for tarballs in (workshop_tarballs, test_tarballs):
        for name, entry in tarballs.items():
            url, integrity = entry["url"], entry["integrity"]
            if (archive_urls.setdefault(integrity, url) != url
                    or archive_digests.setdefault(url, integrity) != integrity):
                raise ValueError(f"Conflicting lock entries for {name}")
    reference = json.loads((root / REFERENCE).read_text(), object_pairs_hook=unique_object)
    required = {"tests/package.json", "tests/package-lock.json"}
    required.update(f"workshop/{name}" for name in REQUIRED_WORKSHOP_FILES)
    if not isinstance(reference, dict) or not required.issubset(reference):
        raise ValueError(f"Missing required reference inputs in {REFERENCE}")
    for path, digest in reference.items():
        if not isinstance(digest, str) or not re.fullmatch(SHA256_PATTERN, digest):
            raise ValueError(f"Invalid reference SHA-256 for {path}")
    rebuild = literal_pins(root, REBUILD, {
        "REVISION": r"[0-9a-f]{40}", "SOURCE_SHA256": SHA256_PATTERN, "PATCH_SHA256": SHA256_PATTERN,
        "NODE_VERSION": "v" + VERSION, "RELEASE_SHA256": SHA256_PATTERN, "REBUILT_SHA256": SHA256_PATTERN,
        "LAVISH_VERSION": VERSION, "PNPM_VERSION": VERSION, "PNPM_INTEGRITY": r"sha512-.+",
    })
    check_integrity(rebuild["PNPM_INTEGRITY"], REBUILD)
    if rebuild["PATCH_SHA256"] != workshop_evidence[WORKSHOP_PATCH]:
        raise ValueError(f"Workshop rebuild PATCH_SHA256 disagrees with {WORKSHOP_PATCH}")
    if rebuild["LAVISH_VERSION"] != manifest["dependencies"]["lavish-axi"]:
        raise ValueError("Workshop rebuild and npm Lavish versions disagree")
    evidence = {
        GATE: {"files": file_hashes(root, tracked, common + ("tools/check_gate_upgrade.py", "tools/test_offline_gate.py",
                   "tools/test_gatekeeper_candidate.py", "tools/integrations/gate.md",
                   "README.md", "tests/skills/gatekeeper/test_install.py", GATE_CHECKER,
                   "skills/gatekeeper/agents/openai.yaml",
                   "tools/test_gate_readiness.py", "tools/test_gate_review.py",
                   "tools/test_managed_gate.py", "tools/test_no_mistakes_wrapper.py", ".no-mistakes.yaml",
                   ".github/pull_request_template.md"), common_dirs + (GATE_SKILL, "skills/setup-pstack")),
               "tools": {"skills": installer, "node": node}},
        WORKSHOP: {"files": workshop_evidence,
                   "tools": {"skills": installer, "playwright": test_manifest["devDependencies"]["playwright"],
                             "lavish_source": {"revision": rebuild["REVISION"], "sha256": rebuild["SOURCE_SHA256"],
                                               "version": rebuild["LAVISH_VERSION"]},
                             "pnpm": {"version": rebuild["PNPM_VERSION"], "integrity": rebuild["PNPM_INTEGRITY"]},
                             "rebuild": {"node": rebuild["NODE_VERSION"], "release_sha256": rebuild["RELEASE_SHA256"],
                                         "rebuilt_sha256": rebuild["REBUILT_SHA256"], "patch_sha256": rebuild["PATCH_SHA256"]},
                             "java": java, "tlc": {"version": tlc_version, "sha256": tlc_digest}},
                   "npm_tarballs": {WORKSHOP_LOCK: workshop_tarballs, TEST_LOCK: test_tarballs}},
    }
    documented = documents_test_prerequisites(root, tracked)
    for component in evidence.values():
        component["test_prerequisites_documented"] = documented
    references = {name: evidence[GATE]["files"][f"{GATE_SKILL}/references/{name}"]
                  for name in ("gated-publish.md", "usage-limit-recovery.md")}
    if literal_assignments(root, GATE_CHECKER, {"expected"}).get("expected") != references:
        raise ValueError(f"Expected matching Gatekeeper reference SHA-256 pins in {GATE_CHECKER}")
    descriptions = {
        GATE: (gate_source(root), gate_files, {"go": go, "retained_go": retained_go, "python": python},
               {"python": ">=3.12"}),
        WORKSHOP: (workshop_tarballs["node_modules/lavish-axi"], workshop_files,
                   {"node": node}, manifest["engines"]),
    }
    if not isinstance(lock["targets"], dict) or lock["targets"].keys() != baselines.keys():
        raise ValueError("Missing or unsupported planned target")
    for target, platform in lock["targets"].items():
        if (not isinstance(platform, dict) or platform.keys() != {"os", "arch", "baseline"}
                or target != f"{platform['os']}-{platform['arch']}"):
            raise ValueError(f"Unsupported or ambiguous target: {target}")
        if platform["baseline"] != baselines[target]:
            raise ValueError(f"Unreviewed OS baseline for {target}")
    components = {}
    for component, (source, files, toolchain, runtime) in descriptions.items():
        inputs = {"schema_version": SCHEMA_VERSION, "component": component, "source": source,
                  "files": files, "toolchain": toolchain, "runtime": runtime, "packaging_revision": 1}
        recipe = sha256(canonical(inputs))
        targets = {}
        for target, platform in lock["targets"].items():
            target_inputs = dict(platform)
            if component == WORKSHOP:
                abi = lock["node_abi"].get(node, "")
                if not re.fullmatch(r"[1-9]\d*", abi):
                    raise ValueError(f"Missing ABI pin for Node {node}")
                target_inputs["node_abi"] = abi
            missing = sorted(lock["unresolved"]["common"] + lock["unresolved"][component])
            if platform["baseline"] is None:
                missing.append("OS baseline")
            target_record = {"target": target_inputs, "unresolved": missing, "identities": {}}
            for mode in ("local", "prebuilt"):
                identity = {"schema_version": SCHEMA_VERSION, "recipe_sha256": recipe,
                            "target": target_inputs, "build_mode": mode}
                digest = sha256(canonical(identity))
                target_record["identities"][mode] = {"input_sha256": digest, "build_id": digest[:24]}
            targets[target] = target_record
        components[component] = {"product": PRODUCTS[component], "inputs": inputs, "recipe_sha256": recipe,
                                 "targets": targets, "evidence": evidence[component]}
    return {"schema_version": SCHEMA_VERSION, "components": components}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--write", action="store_true", help="Regenerate installed skill metadata")
    modes.add_argument("--check", action="store_true", help="Check installed skill metadata for drift")
    args = parser.parse_args()
    try:
        if args.write or args.check:
            for path in METADATA.values():
                destination = ROOT
                for part in Path(path).parts:
                    destination /= part
                    if destination.is_symlink():
                        raise ValueError(f"Invalid metadata destination: {path}")
                if not destination.parent.is_dir() or (destination.exists() and not destination.is_file()):
                    raise ValueError(f"Invalid metadata destination: {path}")
        record = inventory(ROOT)
        if args.write or args.check:
            for component, path in METADATA.items():
                metadata = {key: value for key, value in record["components"][component].items() if key != "evidence"}
                expected = canonical(metadata) + b"\n"
                if args.write:
                    (ROOT / path).write_bytes(expected)
                elif not (ROOT / path).is_file() or (ROOT / path).read_bytes() != expected:
                    raise ValueError(f"Stale {path}. Run inventory.py --write and review the diff.")
            print("Build input metadata " + ("generated" if args.write else "matches"))
        else:
            sys.stdout.buffer.write(canonical(record) + b"\n")
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Inventory failed: {error}\n")


if __name__ == "__main__":
    main()
