"""Trace static Checkout links across local Git repositories.

Requires Python, Git, ripgrep and Bun's YAML reader. Tested with Python 3.14.7.
Checkout follows TypeScript fetch
calls in symbols named checkout to FastAPI routes and Python Kafka subscribers.
Links backed by Compose configuration evidence are marked supported. Other
resolved links are candidates.
Kafka support requires an explicitly advertised broker endpoint and network evidence for both clients.
Compose overrides leave deployment evidence unresolved.
The scanner reports unclassified indirect sends in Python files that import kafka
as unresolved. It can also flag unrelated sends in those files.
Runtime execution is unverified. Markdown output includes Checkout and a service
inventory with calls to /health. Use --json for endpoint revisions, dirty states
and SHA-256 file digests, alongside source locations and link reasons.
"""

import argparse
import ast
from datetime import UTC, datetime, timedelta
import sys
import time
from collections import defaultdict
from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from html import escape


def digest(data):
    return sha256(data).hexdigest()


def repository(root, repo, *, watch=False):
    marker = repo / ".git"
    directory = marker
    if marker.is_symlink():
        raise ValueError("linked Git metadata")
    if marker.is_file():
        directory = repo / marker.read_text().strip().removeprefix("gitdir: ")
    directory = directory.resolve()
    if not directory.is_relative_to(root):
        raise ValueError("external Git directory")
    if watch and not stat.S_ISREG((directory / "HEAD").lstat().st_mode):
        raise ValueError("missing Git HEAD")
    common = directory / "commondir"
    if common.is_symlink():
        raise ValueError("linked Git metadata")
    common = (directory / common.read_text().strip()).resolve() if common.exists() else directory
    if not common.is_relative_to(root) or (common / "config").is_symlink():
        raise ValueError("external Git metadata")

    def git(*args):
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=repo,
            env={
                "PATH": os.environ["PATH"],
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_NO_LAZY_FETCH": "1",
            },
            capture_output=True,
            timeout=10,
        )
        if result.returncode == 1 and args[0] in {"config", "rev-parse"}:
            return ""
        result.check_returncode()
        return os.fsdecode(result.stdout).rstrip("\n")

    if watch and git("rev-parse", "--show-toplevel") != str(repo):
        raise ValueError("unexpected Git worktree root")
    keys = git("config", "--local", "--no-includes", "--name-only", "--list").lower().splitlines()
    if any(
        key.startswith(
            (
                "include.", "includeif.", "filter.", "core.worktree", "extensions.worktreeconfig",
                "core.excludesfile", "core.attributesfile",
            )
        )
        for key in keys
    ):
        raise ValueError("unsupported Git configuration")
    origin = git("config", "--local", "--no-includes", "--get", "remote.origin.url")
    if origin:
        origin = (
            re.sub(r"^(?:\w+://)?(?:[^/@]+@)?([^/:]+)[:/]", lambda m: m[1].lower() + "/", origin)
            .rstrip("/")
            .removesuffix(".git")
        )
    revision = git("rev-parse", "--verify", "--quiet", "HEAD") or "unborn"
    status = git(
        "status", "--porcelain", "--untracked-files=normal", "-z", "--ignore-submodules=all"
    )
    identity = origin or str(common.relative_to(root))
    return dict(
        path=str(repo.relative_to(root)),
        identity=digest(os.fsencode(identity)),
        revision=revision,
        dirty=bool(status),
    )


def files(root):
    args = [
        "rg",
        "--files",
        "-0",
        "--hidden",
        "--no-config",
        "--no-ignore-parent",
        "--no-ignore-global",
        "--no-require-git",
    ]
    for pattern in (
        "**/.git/objects",
        "**/.git/logs",
        "node_modules",
        "vendor",
        ".venv",
        ".env*",
        "*secret*",
        "*credential*",
        "*.pem",
        "*.key",
        "*password*",
        "*{private,api}[-_.]key*",
        "*{private,api}key*",
        "*{api,access,auth,refresh,bearer}[-_.]token*",
        "*{api,access,auth,refresh,bearer}token*",
        "{token,tokens}",
        "*[-_.]{token,tokens}",
        "{token,tokens}.*",
        "*[-_.]{token,tokens}.*",
    ):
        args += ["--iglob", "!" + pattern]
    output = subprocess.run(args, cwd=root, capture_output=True)
    if output.returncode and (output.returncode != 1 or output.stderr):
        raise OSError("workspace enumeration failed")
    for name in sorted(output.stdout.split(b"\0")):
        if name:
            yield root / os.fsdecode(name)


def python_facts(text):
    tree = ast.parse(text)

    def literal(arg):
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value

    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    app = object()
    unresolved_app = object()
    kafka_file = any(
        isinstance(node, ast.ImportFrom) and node.module == "kafka"
        or isinstance(node, ast.Import) and any(alias.name == "kafka" for alias in node.names)
        for node in ast.walk(tree)
    )
    subscriptions = {}
    first_use = {}
    active = set()
    deferred = set()
    receivers = {}
    bootstrap = "os.environ['KAFKA_BOOTSTRAP_SERVERS']"
    unresolved_bootstrap = set()

    def binding(call, names):
        if any(
            kw.arg is None or kw.arg == "security_protocol" and literal(kw.value) != "PLAINTEXT"
            for kw in call.keywords
        ):
            return False
        if names.get("os") != "os" or not any(
            kw.arg == "bootstrap_servers" and ast.unparse(kw.value) == bootstrap
            for kw in call.keywords
        ):
            return False
        if bootstrap in names:
            unresolved_bootstrap.add(call.lineno)
            return False
        return True

    def changes_bootstrap(item, parent, environments):
        if isinstance(item, ast.AugAssign) and ast.unparse(item.target) in environments:
            return True
        if isinstance(item, ast.Attribute) and isinstance(item.ctx, ast.Load):
            if ast.unparse(item.value) not in environments:
                return False
            direct = isinstance(parent, ast.Call) and parent.func is item
            if item.attr == "update":
                return not direct or bool(parent.args) or any(
                    kw.arg in (None, "KAFKA_BOOTSTRAP_SERVERS") for kw in parent.keywords
                )
            if item.attr in {"pop", "setdefault", "__setitem__", "__delitem__"}:
                return not direct or not parent.args or literal(parent.args[0]) in (
                    None, "KAFKA_BOOTSTRAP_SERVERS"
                )
            return item.attr in {"clear", "popitem", "__ior__"}
        if not isinstance(item, (ast.Subscript, ast.Attribute)) or not isinstance(
            item.ctx, (ast.Store, ast.Del)
        ):
            return False
        if isinstance(item, ast.Subscript):
            return ast.unparse(item.value) in environments and literal(item.slice) in (
                None, "KAFKA_BOOTSTRAP_SERVERS"
            )
        return ast.unparse(item) in environments

    def callback_clients(value):
        if not isinstance(value, tuple):
            return
        callback, defining = value
        if callback == "mutate":
            yield from defining
        elif isinstance(callback, (*functions, ast.Lambda)):
            for ref in ast.walk(callback):
                if isinstance(ref, ast.Name) and isinstance(ref.ctx, ast.Load):
                    binding = defining.get(ref.id)
                    if isinstance(binding, dict) or (
                        isinstance(binding, tuple) and isinstance(binding[0], (*functions, ast.Lambda))
                    ):
                        for visible in defining.values():
                            yield from captured_clients(visible)
                        return
                    yield from captured_clients(binding)

    def resolve(ref, names):
        if isinstance(ref, ast.Lambda):
            return ref, names
        if isinstance(ref, ast.Name):
            return names.get(ref.id)
        if isinstance(ref, (ast.IfExp, ast.BoolOp)):
            choices = (ref.body, ref.orelse) if isinstance(ref, ast.IfExp) else ref.values
            clients = frozenset(
                client for choice in choices
                for client in callback_clients(resolve(choice, names))
            )
            if clients:
                return "mutate", clients
        if isinstance(ref, ast.Call) and isinstance(ref.func, ast.Name):
            methods = names.get(ref.func.id)
            if isinstance(methods, dict):
                return methods
        if isinstance(ref, ast.Attribute):
            methods = resolve(ref.value, names)
            if isinstance(methods, dict):
                return methods.get(ref.attr)
            if ref.attr == "poll" and isinstance(methods, frozenset):
                return "poll", methods
            if ref.attr in {"subscribe", "unsubscribe", "assign", "close"}:
                clients = frozenset(consumer_refs(ref.value, names))
                if clients:
                    return "mutate", clients

    def called_helper(ref, names):
        definition = resolve(ref, names)
        return definition.get("__init__") if isinstance(definition, dict) else definition

    def defaults(node):
        return (arg for arg in node.args.defaults + node.args.kw_defaults if arg is not None)

    unsupported_defaults = {
        node for node in ast.walk(tree) if isinstance(node, (*functions, ast.Lambda))
        and any(not isinstance(arg, ast.Constant) for arg in defaults(node))
    }
    completed = set()

    def scope(node, outer, seen=None, exports=None):
        if seen is None:
            seen = set()
        seen.add(node)
        writes = defaultdict(list)
        environments = outer.get("os.environ", {"os.environ"}).copy()
        called = set()
        environment_checks = []

        def collect(item, direct=False, parent=None):
            if isinstance(item, (*functions, ast.Lambda)):
                for default in defaults(item):
                    collect(default)
            if isinstance(item, (*functions, ast.ClassDef)):
                writes[item.name].append(item)
                if isinstance(item, ast.ClassDef):
                    environment_checks.append((item, parent))
                return
            if isinstance(item, ast.Lambda):
                return
            if isinstance(item, (ast.Yield, ast.YieldFrom)):
                deferred.add(node)
            if isinstance(item, ast.arg):
                writes[item.arg].append(receivers.get(item))
            if isinstance(item, ast.Call):
                called.add(item.func)
            if isinstance(item, ast.Name) and isinstance(item.ctx, (ast.Store, ast.Del)):
                writes[item.id].append(item if direct else None)
            if isinstance(item, (ast.Name, ast.Attribute, ast.Subscript, ast.AugAssign)):
                environment_checks.append((item, parent))
            if isinstance(item, (ast.Import, ast.ImportFrom)):
                for alias in item.names:
                    name = alias.asname or alias.name.split(".")[0]
                    if (
                        isinstance(item, ast.ImportFrom)
                        and item.module == "os"
                        and alias.name == "environ"
                    ):
                        environments.add(name)
                    elif isinstance(item, ast.Import) and alias.name == "os":
                        environments.add(f"{name}.environ")
                    writes[name].append(item if direct else None)
            if isinstance(item, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and item.name:
                writes[item.name].append(None)
            if isinstance(item, (ast.Global, ast.Nonlocal)):
                for name in item.names:
                    writes[name].append(None)
            for child in ast.iter_child_nodes(item):
                collect(child, direct and isinstance(item, (ast.Assign, ast.AnnAssign)), item)

        body = node.body if isinstance(node.body, list) else [node.body]
        if isinstance(node, (*functions, ast.Lambda)):
            collect(node.args)
        for statement in body:
            collect(statement, direct=True)
        names = outer.copy()
        names["os.environ"] = environments
        defining = outer if isinstance(node, ast.ClassDef) else names
        for name, values in writes.items():
            value = values[0] if len(values) == 1 else None
            if isinstance(value, functions):
                value = (value, defining)
            elif isinstance(value, ast.ClassDef):
                methods = {}
                for method in value.body:
                    if isinstance(method, functions):
                        decorators = {d.id for d in method.decorator_list if isinstance(d, ast.Name)}
                        if not method.decorator_list or decorators & {"staticmethod", "classmethod"}:
                            methods[method.name] = (method, defining)
                            positional = method.args.posonlyargs + method.args.args
                            if "staticmethod" not in decorators and positional:
                                receivers[positional[0]] = methods
                value = methods
            names[name] = value
        for statement in body:
            if isinstance(statement, (ast.Assign, ast.AnnAssign)):
                definition = resolve(statement.value, names)
                if isinstance(definition, (tuple, dict)) and not captured_clients(definition):
                    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                    for target in targets:
                        if isinstance(target, ast.Name) and names.get(target.id) is target:
                            names[target.id] = definition
        for item, parent in environment_checks:
            if isinstance(item, ast.ClassDef):
                if bootstrap in scope(item, names, seen, exports=environments):
                    names[bootstrap] = None
                continue
            if isinstance(item, (ast.Name, ast.Attribute)) and isinstance(item.ctx, ast.Load):
                ref = ast.unparse(item)
                if isinstance(names.get(ref.partition(".")[0]), dict):
                    attributes = {
                        path[len(ref) + 1:].partition(".")[0]
                        for path in environments if path.startswith(ref + ".")
                    }
                    if attributes and not (
                        isinstance(parent, ast.Attribute) and parent.value is item and parent.attr in attributes
                    ):
                        names[bootstrap] = None
                module = f"{ref}.environ" in environments
                if module or ref in environments:
                    if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is item:
                        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
                        for target in targets:
                            if isinstance(target, ast.Name):
                                environments.add(f"{target.id}.environ" if module else target.id)
                            else:
                                names[bootstrap] = None
                    elif not (
                        isinstance(parent, ast.Attribute) and parent.value is item
                        or not module and isinstance(parent, ast.Subscript) and parent.value is item
                    ):
                        names[bootstrap] = None
            if changes_bootstrap(item, parent, environments):
                names[bootstrap] = None
        if exports is not None:
            exports.update(
                f"{node.name}.{ref}" for ref in environments if ref.partition(".")[0] in writes
            )
        for ref in called:
            definition = called_helper(ref, names)
            if not isinstance(definition, tuple):
                continue
            helper, defining = definition
            if isinstance(helper, str):
                continue
            if helper not in seen and bootstrap in scope(helper, defining, seen):
                names[bootstrap] = None
                break
        return names

    def consumer_refs(expression, names, escaping=False):
        if isinstance(expression, (ast.Compare, ast.UnaryOp)):
            return
        if isinstance(expression, ast.Call):
            if isinstance(expression.func, ast.Name) and names.get(expression.func.id) == "kafka.KafkaConsumer":
                yield expression
        elif isinstance(expression, (ast.Name, ast.Attribute, ast.Lambda)):
            if not escaping and not isinstance(expression, ast.Name):
                return
            value = resolve(expression, names)
            if isinstance(value, frozenset):
                yield from value
            elif escaping:
                yield from callback_clients(value)
        elif isinstance(expression, ast.IfExp):
            yield from consumer_refs(expression.body, names, escaping)
            yield from consumer_refs(expression.orelse, names, escaping)
        else:
            for child in ast.iter_child_nodes(expression):
                yield from consumer_refs(child, names, escaping)

    def may_exit(node, in_nested_loop=False):
        if isinstance(node, (*functions, ast.ClassDef)):
            return False
        if isinstance(node, (ast.Break, ast.Continue)):
            return not in_nested_loop
        if isinstance(node, (ast.Return, ast.Raise)):
            return True
        nested = in_nested_loop or isinstance(node, (ast.For, ast.AsyncFor, ast.While))
        return any(
            may_exit(child, nested) for child in ast.iter_child_nodes(node)
            if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
        )

    def captured_clients(value):
        if isinstance(value, frozenset):
            return value
        if isinstance(value, tuple) and isinstance(value[0], str):
            return value[1]
        return ()

    def after_statement(blocked, statement, names):
        if blocked is not None and may_exit(statement):
            return blocked.union(*(captured_clients(v) for v in names.values()))
        return blocked

    def walk_body(function, names, blocked=frozenset()):
        if isinstance(function, ast.Lambda):
            yield from walk(function.body, names, "lambda", None, blocked=blocked)
            return
        cleanup = unsupported_defaults and not active and unsupported_defaults.issubset(function.body)
        for statement in function.body:
            if cleanup and statement in unsupported_defaults:
                completed.update(client for client, use in first_use.items() if use == "consumed")
                cleanup = False
            yield from walk(statement, names, function.name, function.lineno, blocked=blocked)
            blocked = after_statement(blocked, statement, names)

    def walk(node, names, symbol="module", owner=0, enclosing=None, blocked=frozenset()):
        nonlocal first_use
        if isinstance(node, ast.Lambda) or active and isinstance(node, (*functions, ast.ClassDef)):
            return
        if enclosing is None:
            enclosing = names
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                if names.get(name) is not node:
                    continue
                if isinstance(node, ast.ImportFrom) and not node.level:
                    names[name] = f"{node.module}.{alias.name}"
                elif isinstance(node, ast.Import) and alias.name == "os":
                    names[name] = "os"
            return
        if isinstance(node, functions):
            symbol, owner = node.name, node.lineno
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and isinstance(dec.func.value, ast.Name)
                    and (receiver := names.get(dec.func.value.id)) in (app, unresolved_app)
                ):
                    method = dec.func.attr.upper()
                    if method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                        route = literal(dec.args[0]) if receiver is app and dec.args else None
                        yield dec.lineno, symbol, "route", route, dict(method=method, owner=owner)
            local = scope(node, enclosing)
            captured = {client for value in enclosing.values() for client in captured_clients(value)}
            outer_use, first_use = first_use, {}
            yield from walk_body(node, local)
            for client, use in first_use.items():
                if client not in captured or enclosing is module_scope and use == "cancelled":
                    outer_use.setdefault(client, use)
            first_use = outer_use
            return
        if isinstance(node, ast.ClassDef):
            local = scope(node, enclosing)
            for statement in node.body:
                yield from walk(statement, local, node.name, None, enclosing)
            return
        if isinstance(node, ast.Call):
            definition = called_helper(node.func, names)
            if not active and definition == "kafka.KafkaConsumer":
                subscriptions[node] = (symbol, binding(node, names))
            if (
                not active
                and not unsupported_defaults
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "send"
            ):
                receiver = node.func.value.id if isinstance(node.func.value, ast.Name) else None
                producer = names.get(receiver)
                topic = literal(node.args[0]) if node.args else None
                if isinstance(producer, bool):
                    yield node.lineno, symbol, "send", topic, dict(bound=producer, owner=owner)
                elif kafka_file and (receiver is None or receiver in names or topic is not None):
                    yield node.lineno, symbol, "send", None, {}
        for child in ast.iter_child_nodes(node):
            if (
                isinstance(node, ast.Call) and child is not node.func and not isinstance(child, ast.keyword)
                or isinstance(node, (ast.keyword, ast.Return, ast.Yield, ast.YieldFrom, ast.Starred,
                                     ast.List, ast.Tuple, ast.Set, ast.Dict, ast.NamedExpr))
                or isinstance(node, ast.Assign) and child is node.value
                and any(not isinstance(t, ast.Name) for t in node.targets)
                or isinstance(node, ast.AnnAssign) and child is node.value and not isinstance(node.target, ast.Name)
            ):
                invalidate_unread(consumer_refs(child, names, escaping=True))
            straight = blocked is not None and (
                isinstance(node, (ast.Module, ast.Expr, ast.Assign, ast.AnnAssign, ast.Return, ast.Await,
                                  ast.Call, ast.keyword, ast.Starred))
                or isinstance(node, ast.Try) and child in node.body
                or isinstance(node, ast.While) and isinstance(node.test, ast.Constant)
                and node.test.value is True and child in node.body
            )
            yield from walk(child, names, symbol, owner, enclosing, blocked=blocked if straight else None)
            if straight and isinstance(child, ast.stmt):
                blocked = after_statement(blocked, child, names)
            if isinstance(node, (ast.For, ast.AsyncFor)) and child is node.iter and isinstance(child, ast.Name):
                record_consumption(names.get(child.id), blocked)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            call = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            clients = names.get(call.id) if isinstance(call, ast.Name) else None
            method = resolve(call, names)
            definite = blocked is not None and (isinstance(clients, frozenset) or isinstance(call, ast.Constant))
            if call is not None and not isinstance(call, (ast.Name, ast.Constant, ast.Call)):
                clients = frozenset(consumer_refs(call, names))
            for target in targets:
                if not isinstance(target, ast.Name) or call is None:
                    continue
                prior = names.get(target.id)
                if isinstance(method, tuple) and (captured_clients(method) or isinstance(method[0], ast.Lambda)):
                    if blocked is not None:
                        names[target.id] = method
                    else:
                        for client in consumer_refs(call, names, escaping=True):
                            first_use.setdefault(client, "changed")
                elif isinstance(clients, frozenset) and clients:
                    if not definite and isinstance(prior, frozenset):
                        names[target.id] = prior | clients
                    else:
                        names[target.id] = clients
                elif definite and isinstance(prior, frozenset):
                    names[target.id] = None
                elif isinstance(prior, tuple) and captured_clients(prior):
                    if blocked is not None or prior[0] == "poll":
                        names[target.id] = None
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
                constructor = names.get(call.func.id)
                for target in targets:
                    if not isinstance(target, ast.Name) or names.get(target.id) is not target:
                        if constructor == "kafka.KafkaConsumer":
                            first_use[call] = "changed"
                        elif isinstance(target, ast.Name) and constructor == "fastapi.FastAPI":
                            names[target.id] = unresolved_app
                        continue
                    if constructor == "fastapi.FastAPI":
                        names[target.id] = app
                    elif constructor == "kafka.KafkaProducer":
                        names[target.id] = binding(call, names)
                    elif constructor == "kafka.KafkaConsumer":
                        names[target.id] = frozenset([call])
        if isinstance(node, ast.Call):
            if isinstance(definition, tuple):
                helper, defining = definition
                if isinstance(helper, str):
                    if helper == "poll":
                        record_consumption(defining, blocked)
                    else:
                        for client in defining:
                            first_use.setdefault(client, "changed")
                elif helper not in active and (active or any(map(captured_clients, names.values()))):
                    local = scope(helper, defining)
                    if isinstance(helper, ast.AsyncFunctionDef) or helper in deferred:
                        invalidate_unread(callback_clients(definition))
                        return
                    active.add(helper)
                    yield from walk_body(helper, local, blocked)
                    active.remove(helper)

    def invalidate_unread(clients):
        for client in clients:
            if first_use.get(client) != "consumed":
                first_use[client] = "cancelled"

    def record_consumption(clients, blocked):
        if not isinstance(clients, frozenset):
            return
        if unsupported_defaults and active:
            return
        for client in clients:
            if first_use.get(client) == "changed":
                first_use[client] = "cancelled"
        if blocked is not None and len(clients) == 1 and not clients & blocked:
            first_use.setdefault(next(iter(clients)), "consumed")

    module_scope = scope(tree, {})
    yield from walk(tree, module_scope)
    if unsupported_defaults and kafka_file:
        line = min(node.lineno for node in unsupported_defaults)
        yield line, "", "Kafka evidence (unsupported default)", None, {}
        for client in subscriptions:
            if client not in completed or first_use.get(client) != "consumed":
                first_use[client] = "cancelled"
    for line in sorted(unresolved_bootstrap):
        yield line, "", "Kafka bootstrap environment", None, {}
    for call, (symbol, bound) in subscriptions.items():
        topics = [] if first_use.get(call) in ("changed", "cancelled") else call.args
        for arg in topics or [None]:
            yield call.lineno, symbol, "subscribe", literal(arg), dict(bound=bound)


def fetches(text):
    binding_header = re.compile(r"\b(?:for(?:\s+await)?|catch)\s*\(")
    block_start = re.compile(r"\s*(\{)")
    assignment = re.compile(r"\s*=(?!=|>)")
    space = r"(?:\s|/\*.*?\*/|//[^\n]*\n)*"
    write = rf"{space}(?:\?\?|\|\||&&)?=(?!=|>)"
    target = r"(?:\{[^{}]*\bfetch\b[^{}]*\}|\[[^\]]*\bfetch\b[^\]]*\]|fetch\b)"
    next_binding = re.compile(rf"{space}({target})", re.S)
    type_query = re.compile(rf"\btypeof{space}$", re.S)
    callback = r"\([^()]*\)\s*=>"
    params = rf"\((?:[^()]|{callback})*\)"
    result_type = r"(?:(?<=\))\s*:[^=;{}()]*)?"
    tokens = re.compile(
        r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/"""
        rf"|\bfunction\b\s*(?P<fn>\w*)\s*(?P<params>{params}){result_type}\s*\{{"
        r"|(?:(?:\b(?:const|let|var)\s+(?P<arrow>\w+)\s*=\s*)?"
        rf"(?:\basync\s*)?(?P<args>{params}|\b\w+){result_type}\s*)?"
        r"(?P<boundary>=>)\s*(?P<block>\{)?"
        r"|(?P<local>\bimport\s+(?:[\w$]+\s*,\s*)?(?:\{[^}]*\}|\*\s+as\s+[\w$]+|[\w$]+)"
        rf"|\b(?:const|let|var|class)\s+{target}"
        rf"|(?P<assignment>(?<![\w.$]){target}{write}))"
        r"|(?P<declaration>\b(?:const|let|var)\b)"
        rf"|(?P<global_write>\b(?:globalThis|window|self|global){space}"
        rf"""(?:\.{space}fetch|\[\s*["']fetch["']\s*\]){write})"""
        rf"|(?P<header>{binding_header.pattern})"
        rf"|(?P<call>(?:(?P<member>\.{space})|(?<![\w.$]))fetch\s*\()"
        r"|[{}()\[\],;]"
        r"|\n(?=\s*(?:return|const|let|var|export|function)\b)|(?<=\))\n(?=\s*(?:await|fetch)\b)",
        re.S,
    )
    literal = re.compile(
        r"""\s*['"]https?://([\w.-]+):(\d{1,5})(/[\w./-]*)['"]"""
        r"""(?:\s*,\s*\{\s*method\s*:\s*['"]([A-Za-z]+)['"]"""
        r"""(?:\s*,\s*body\s*:\s*\w+)?\s*,?\s*\})?\s*,?\s*\)"""
    )

    def binds_fetch(declaration):
        def local_names(group):
            return re.sub(r"\b\w+\s*(?:\bas\b|:)\s*(?=\w)", "", group[0])

        bindings = re.sub(r"\{[^{}]*\}", local_names, declaration)
        return re.search(r"\bfetch\b", bindings)

    control = re.compile(
        r"(?:^|[;{}]|\b(?:else|try|finally|do|catch)|\b(?:if|for(?:\s+await)?|while|switch|catch)\s*\([^{}]*\))\s*$"
    )
    scopes = [("", False, -1, -1)]
    declarations = {}
    shadowed = set()
    calls = []
    line, offset = 1, 0
    for token in tokens.finditer(text):
        value = token[0]
        if token["declaration"] or token["arrow"] or token["local"] and not token["assignment"]:
            kind = value.split()[0]
            if kind in ("const", "let", "var"):
                _, _, block, function = scopes[-1]
                declarations[block] = function if kind == "var" else block
        if value in (",", ";", ")", "]", "}", "\n"):
            while scopes[-1][1]:
                scopes.pop()
            _, _, block, function = scopes[-1]
            if value == ",":
                if block in declarations and (binding := next_binding.match(text, token.end())):
                    if binds_fetch(binding[1]):
                        shadowed.add(declarations[block])
            else:
                declarations.pop(block, None)
            if value in ")]}" and len(scopes) > 1:
                _, _, opening, function = scopes.pop()
                if value == ")" and (header := binding_header.match(text, opening)):
                    binding = text[header.end():token.start()].strip()
                    local = header[0].startswith("catch")
                    if not local:
                        binding = re.split(r"\s+(?:of|in)\s+|[;=]", binding, maxsplit=1)[0]
                        local = bool(re.match(r"(?:let|const)\b", binding))
                    if opening in shadowed or binds_fetch(binding):
                        body = block_start.match(text, token.end()) if local else None
                        shadowed.add(body.start(1) if body else function)
                elif value in "]}" and assignment.match(text, token.end()):
                    if binds_fetch(text[opening:token.end()]):
                        shadowed.add(function)
        elif token["global_write"]:
            if not type_query.search(text, 0, token.start()):
                shadowed.add(-1)
        elif token["local"] or token["params"] is not None or token["boundary"]:
            symbol = token["fn"] or token["arrow"] or ""
            if symbol == "fetch" or (token["local"] and binds_fetch(value)):
                _, _, block, function = scopes[-1]
                if not token["assignment"] or shadowed.isdisjoint(s[2] for s in scopes):
                    shadowed.add(function if token["assignment"] or value.startswith("var") else block)
            if token["local"]:
                continue
            expression = bool(token["boundary"] and not token["block"])
            scopes.append((symbol, expression, token.start(), token.start()))
            parameters = token["args"] if token["boundary"] else token["params"]
            if parameters is None or binds_fetch(re.sub(callback, "", parameters)):
                shadowed.add(token.start())
        elif token["header"] or value in ("{", "(", "[") or token["call"]:
            if value == "{" and not control.search(text, 0, token.start()):
                scopes.append(("", False, token.start(), scopes[-1][3]))
                shadowed.add(token.start())
                continue
            symbol = scopes[-1][0]
            if token["call"] and not token["member"]:
                line += text.count("\n", offset, token.start())
                offset = token.start()
                calls.append((line, symbol, token.end(), tuple(scope[2] for scope in scopes)))
            scopes.append((symbol, False, token.start(), scopes[-1][3]))
    for number, symbol, start, owners in calls:
        match = literal.match(text, start)
        if match and shadowed.isdisjoint(owners):
            yield (
                number,
                symbol,
                "fetch",
                match[3],
                dict(host=match[1], port=match[2], method=(match[4] or "GET").upper()),
            )
        else:
            yield number, symbol, "fetch", None, {}


def tcp_ports(service):
    def number(value):
        if not re.fullmatch(r"[1-9][0-9]{0,4}", str(value)) or int(value) > 65535:
            raise ValueError
        return str(value)

    for field in ("ports", "expose"):
        entries = service.get(field, [])
        if not isinstance(entries, list):
            raise ValueError
        for entry in entries:
            if field == "ports" and isinstance(entry, dict):
                if entry.keys() - {"target", "published", "host_ip", "protocol"}:
                    raise ValueError
                target = number(entry["target"])
                protocol = entry.get("protocol", "tcp")
                if "published" in entry:
                    number(entry["published"])
                if "host_ip" in entry:
                    ip_address(str(entry["host_ip"]))
            else:
                if not isinstance(entry, (str, int)):
                    raise ValueError
                value, slash, protocol = str(entry).partition("/")
                if not slash:
                    protocol = "tcp"
                if field == "ports" and ":" in value:
                    prefix, target = value.rsplit(":", 1)
                    if ":" in prefix:
                        host, prefix = prefix.rsplit(":", 1)
                        bracketed = host.startswith("[") and host.endswith("]")
                        address = ip_address(host[1:-1] if bracketed else host)
                        if bracketed != (address.version == 6):
                            raise ValueError
                    number(prefix)
                else:
                    target = value
                target = number(target)
            if protocol == "tcp":
                yield target
            elif protocol not in ("udp", "sctp"):
                raise ValueError


def remote_host(name):
    host = name.lower().rstrip(".")
    return host != "localhost" and not host.endswith(".localhost") and not re.fullmatch(
        r"[0-9.]+", host
    )


class Coverage:
    def __init__(self):
        self.gaps = []
        self.partial = False

    def incomplete(self, reason):
        self.partial = True
        self.gaps.append(reason)


def deployment(path, text, root, coverage):
    with tempfile.TemporaryDirectory() as scratch:
        data = json.loads(
            subprocess.check_output(
                [
                    "bun",
                    "--no-install",
                    "--no-env-file",
                    "-e",
                    "console.log(JSON.stringify(Bun.YAML.parse(await Bun.stdin.text())))",
                ],
                cwd=scratch,
                env={"PATH": os.environ["PATH"], "HOME": scratch},
                input=text.encode(),
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        )
    result = {}
    endpoints = {}
    owners = defaultdict(set)
    images = set()
    declared = data.get("networks", {})
    if not isinstance(declared, dict) or any(
        spec is not None and not isinstance(spec, dict) for spec in declared.values()
    ):
        raise ValueError
    available = {"default", *declared}
    supported = {
        network for network in available if declared.get(network) in (None, {}, {"driver": "bridge"})
    }

    def host_overrides(service):
        extra = service.get("extra_hosts", [])
        if not isinstance(extra, (list, dict)):
            raise ValueError
        hosts = []
        if isinstance(extra, list):
            for entry in extra:
                match = re.fullmatch(r"([\w.-]+)[:=].+", entry) if isinstance(entry, str) else None
                hosts.append(match[1] if match else None)
        else:
            hosts.extend(extra)
        if "hostname" in service:
            hosts.append(service["hostname"])
        if service.keys() & {"links", "external_links", "dns", "dns_search"} or not all(
            isinstance(host, str) and re.fullmatch(r"[\w.-]+", host) for host in hosts
        ):
            hosts = data["services"]
        return {host.lower().rstrip(".") for host in hosts}

    builds = {}
    for name, service in data["services"].items():
        profiled = "profiles" in service
        if profiled:
            profiles = service["profiles"]
            if not isinstance(profiles, list) or not profiles or not all(
                isinstance(profile, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", profile)
                for profile in profiles
            ):
                raise ValueError
        deploy = {} if profiled else service.get("deploy", {})
        if not isinstance(deploy, dict):
            raise ValueError
        counts = {
            str(config[key]) for config, key in ((service, "scale"), (deploy, "replicas"))
            if key in config
        }
        inactive = profiled or counts == {"0"}
        build = service.get("build")
        if isinstance(build, dict):
            build = build.get("context")
        if build:
            try:
                if not isinstance(build, str) or "$" in build or Path(build).is_absolute():
                    raise ValueError
                repo = str((path.parent / build).resolve().relative_to(root))
            except (OSError, ValueError):
                if not inactive:
                    raise
                coverage.incomplete(f"{path.relative_to(root)}: unresolved inactive build")
                continue
            builds.setdefault(repo, name)
        if inactive:
            continue
        ports = set(tcp_ports(service))
        attached = service.get("networks", ["default"])
        if "network_mode" in service:
            if "networks" in service:
                raise ValueError
            if service["network_mode"] not in ("none", "host"):
                coverage.incomplete(f"{path.relative_to(root)}: unresolved network mode")
            attached = []
        if not isinstance(attached, (list, dict)) or not all(
            network in available and re.fullmatch(r"[\w.-]+", network) for network in attached
        ):
            raise ValueError
        networks = supported.intersection(attached)
        for network in attached:
            options = attached[network] if isinstance(attached, dict) else None
            if options is not None:
                if not isinstance(options, dict):
                    raise ValueError
                if options.keys() - {"aliases"}:
                    networks.discard(network)
            names = (options or {}).get("aliases", [])
            if not isinstance(names, list):
                raise ValueError
            for alias in [name, *names, service.get("container_name", name)]:
                if not re.fullmatch(r"[\w.-]+", alias):
                    raise ValueError
                owners[network].add((alias.lower().rstrip("."), name))
        if len(counts) > 1 or any(not re.fullmatch(r"[1-9][0-9]*", count) for count in counts):
            continue
        env = service.get("environment", {})
        if isinstance(env, list):
            entries = env
            env = {}
            for entry in entries:
                key, sep, value = entry.partition("=")
                env[key] = value if sep and key not in env else None
        if not isinstance(env, dict):
            raise ValueError
        literal_keys = all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key) for key in env)
        startup_override = any(
            service.get(key) is not None for key in ("entrypoint", "command", "extends")
        )
        if not build:
            image = service.get("image", "")
            if image:
                images.add(name)
            if remote_host(name) and re.fullmatch(
                r"(?:docker\.io/)?apache/kafka(?::[\w.-]+)?", image
            ):
                if startup_override or "env_file" in service or not literal_keys:
                    continue
                if env.get("KAFKA_PROCESS_ROLES", "broker") not in (
                    "broker", "broker,controller", "controller,broker"
                ):
                    continue
                protocols = env.get("KAFKA_LISTENER_SECURITY_PROTOCOL_MAP", "PLAINTEXT:PLAINTEXT")
                pairs = protocols.split(",") if isinstance(protocols, str) else []
                if not all(re.fullmatch(r"[A-Za-z0-9_-]+:(?:PLAINTEXT|SSL|SASL_PLAINTEXT|SASL_SSL)", p) for p in pairs):
                    continue
                if [p for p in pairs if p.upper().startswith("PLAINTEXT:")] != ["PLAINTEXT:PLAINTEXT"]:
                    continue
                listener = env.get("KAFKA_LISTENERS", "PLAINTEXT://:9092")
                for port in ports:
                    address = f"PLAINTEXT://{name}:{port}"
                    if listener == address:
                        if len(attached) != 1 or name.lower().rstrip(".") in host_overrides(service):
                            continue
                    elif listener not in (f"PLAINTEXT://:{port}", f"PLAINTEXT://0.0.0.0:{port}"):
                        continue
                    if env.get("KAFKA_ADVERTISED_LISTENERS") != address:
                        continue
                    endpoints[f"{name}:{port}"] = networks
            continue
        builds[repo] = name
        broker = env.get("KAFKA_BOOTSTRAP_SERVERS") if literal_keys else None
        if not isinstance(broker, str) or not re.fullmatch(r"[\w.-]+:\d+", broker):
            broker = None
        if repo in result:
            raise ValueError
        if startup_override:
            networks.clear()
        overrides = host_overrides(service)
        result[repo] = (name, ports, broker, networks, overrides, attached)
    for repo, (name, ports, broker, networks, overrides, attached) in result.items():
        visible = {}
        for network in attached:
            for host, owner in owners[network]:
                if visible.setdefault(host, owner) != owner:
                    overrides.add(host)
        if broker and (
            broker.split(":")[0].lower().rstrip(".") in overrides
            or not networks.intersection(endpoints.get(broker, ()))
        ):
            broker = None
        result[repo] = (name, ports, broker, networks, overrides)
    return result, images, builds


def support(source, target, configs):
    for evidence, services, _, _ in configs:
        if source["repo"] not in services or target["repo"] not in services:
            continue
        _, _, broker, networks, overrides = services[source["repo"]]
        host, ports, other, peers, _ = services[target["repo"]]
        if source["type"] == "fetch":
            if (
                remote_host(host)
                and host.lower().rstrip(".") not in overrides
                and networks & peers
                and host == source["host"]
                and source["port"] in ports
            ):
                yield evidence["path"]
        elif source["bound"] and target["bound"] and broker and broker == other:
            yield evidence["path"]


def scan(root, *, watch=False):
    root = root.resolve(strict=True)
    coverage = Coverage()
    fingerprints = {}
    repos = {}
    inventory = []
    configs = []
    paths = list(files(root))
    for path in sorted(paths, key=lambda p: p.name == ".git"):
        if path.name == ".git":
            repos[path.parent] = None
        elif path.name == "HEAD" and path.parent.name == ".git":
            repos[path.parent.parent] = None
    if watch:
        directories = {parent for path in paths for parent in path.relative_to(root).parents}
        for directory in sorted(directories | {Path(".")}):
            repo = root / directory
            if repo in repos or ".git" in directory.parts:
                continue
            if (repo / ".git").exists(follow_symlinks=False):
                repos[repo] = None
    for repo in repos:
        try:
            repos[repo] = repository(root, repo, watch=watch)
        except (OSError, ValueError, subprocess.SubprocessError):
            coverage.incomplete(f"{repo.relative_to(root)}: unavailable repository")
    copies = defaultdict(list)
    override_names = ("compose.override.yaml", "compose.override.yml",
                      "docker-compose.override.yaml", "docker-compose.override.yml")
    overrides = {path.parent: path.name for path in paths if path.name in override_names}
    for path in paths:
        if ".git" in path.relative_to(root).parts:
            continue
        compose = re.fullmatch(r"(?:docker-)?compose\.ya?ml", path.name)
        if not compose and path.suffix not in (".py", ".ts"):
            continue
        repo = next((parent for parent in path.parents if parent in repos), None)
        if (repo is None and not compose) or (repo is not None and not repos[repo]):
            continue
        location = str(path.relative_to(root))
        try:
            if path.resolve() != path or not path.is_file() or path.stat().st_size > 1_000_000:
                raise ValueError
            raw = path.read_bytes()
            fingerprint = digest(raw)
            if watch:
                fingerprints[location] = fingerprint
            text = raw.decode()
            if repo:
                copies[repo].append((str(path.relative_to(repo)), fingerprint))
            if compose:
                override = overrides.get(path.parent)
                if override or any(
                    path.with_name(name).exists(follow_symlinks=False) for name in override_names
                ):
                    suffix = f" {override}" if override else ""
                    coverage.incomplete(f"{location}: unresolved Compose override{suffix}")
                    continue
                services, images, builds = deployment(path, text, root, coverage)
                configs.append((dict(path=location, digest=fingerprint), services, images, builds))
                continue
            facts = python_facts(text) if path.suffix == ".py" else fetches(text)
            for line, symbol, kind, value, extra in facts:
                if not value or kind in ("subscribe", "send") and not re.fullmatch(r"[\w.-]+", value):
                    coverage.gaps.append(f"{location}:{line} unresolved {kind}")
                    continue
                info = repos[repo]
                inventory.append(
                    dict(
                        repo=info["path"],
                        revision=info["revision"],
                        dirty=info["dirty"],
                        path=str(path.relative_to(repo)),
                        line=line,
                        digest=fingerprint,
                        symbol=symbol,
                        type=kind,
                        value=value,
                        **extra,
                    )
                )
        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            SyntaxError,
            RecursionError,
            subprocess.SubprocessError,
        ):
            coverage.incomplete(f"{location}: unsupported or unreadable")
    view = assemble(root, repos, inventory, configs, coverage, copies)
    if watch:
        view.update(fingerprints=fingerprints, status="partial" if coverage.partial else "current")
    return view


def entrypoint(source):
    return (
        source["type"] == "fetch"
        and source["symbol"].lower() == "checkout"
        and source["value"].rstrip("/") != "/health"
    )


def handler(fact):
    return fact["repo"], fact["path"], fact["owner"]


def assemble(root, repos, inventory, configs, coverage, copies):
    groups = defaultdict(lambda: defaultdict(list))
    for repo, info in repos.items():
        if info:
            state = info["revision"], info["dirty"], tuple(copies[repo])
            groups[info["identity"]][state].append(info["path"])
    built_paths = set()
    active_paths = set()
    external_builds = set()
    active_external = set()
    for item, services, _, builds in configs:
        built_paths.update(builds)
        active_paths.update(services)
        external = {repo for repo in builds if not Path(item["path"]).is_relative_to(repo)}
        external_builds.update(external)
        active_external.update(external.intersection(services))
    conflicts = []
    duplicates = set()
    for states in groups.values():
        paths = {name for names in states.values() for name in names}
        active = paths & active_paths
        if active:
            duplicates.update((paths & built_paths) - active)
            external_builds.difference_update(paths - active_external)
        if len(states) < 2:
            continue
        first, *others = states.values()
        conflicts.extend([first[0], other[0]] for other in others)
        configured = paths & external_builds or active or paths & built_paths
        if configured:
            duplicates.update(paths - configured)
    inventory = [item for item in inventory if item["repo"] not in duplicates]
    targets = defaultdict(list)
    for fact in inventory:
        if fact["type"] in ("route", "subscribe"):
            targets[fact["type"], fact["value"], fact.get("method")].append(fact)
    options = []
    events = defaultdict(list)
    evidence = {item["path"]: item for item, _, _, _ in configs}
    for source in inventory:
        kind = source["type"]
        if kind not in ("fetch", "send"):
            continue
        matches = targets[
            "route" if kind == "fetch" else "subscribe", source["value"], source.get("method")
        ]
        if kind == "fetch":
            paired = set()
            declared = set()
            for _, services, _, builds in configs:
                for repo, name in builds.items():
                    if name == source["host"]:
                        declared.add(repo)
                        if repo in services and source["repo"] in services:
                            paired.add(repo)
            matches = (
                [t for t in matches if t["repo"] in paired]
                or [t for t in matches if t["repo"] in declared]
                or [t for t in matches if Path(t["repo"]).name == source["host"]]
            )
        choices = []
        for target in matches:
            paths = set(support(source, target, configs))
            choices.append((target, paths))
        if kind == "send":
            events[handler(source)].extend(choices)
        options.append((source, choices))

    priority = defaultdict(tuple)
    for entry, choices in options:
        if not entrypoint(entry):
            continue
        for route, paths in choices:
            matches_host = Path(route["repo"]).name == entry["host"]
            if matches_host:
                priority.setdefault(route["repo"], (False,))
            for item, services, images, _ in configs:
                built = route["repo"] in services and services[route["repo"]][0] == entry["host"]
                client = entry["repo"] in services
                rank = (item["path"] in paths, built, client, entry["host"] in images)
                if client:
                    priority[entry["repo"]] = max(priority[entry["repo"]], rank)
                if built:
                    route_rank = (
                        *rank, not client and Path(entry["repo"]).name in images,
                        route["repo"] in active_external or matches_host,
                    )
                    priority[route["repo"]] = max(priority[route["repo"]], route_rank)
                for target, bindings in events[handler(route)]:
                    if target["repo"] in services:
                        priority[target["repo"]] = max(
                            priority[target["repo"]], (*rank, item["path"] in bindings)
                        )

    for repo in external_builds:
        priority.setdefault(repo, (False, False))
    for paths in (group for states in groups.values() for group in states.values()):
        names = [name for name in paths if name not in duplicates]
        if not names:
            continue
        best = max(priority[name] for name in names)
        selected = [name for name in names if priority[name] == best]
        selected = [name for name in selected if name in external_builds] or selected
        if best and len(selected) > 1:
            coverage.incomplete("Ambiguous configured copies: " + ", ".join(selected))
            duplicates.update(names)
            continue
        chosen = selected[0]
        duplicates.update(set(names) - {chosen})

    inventory = [item for item in inventory if item["repo"] not in duplicates]
    resolved = []
    http = defaultdict(set)
    events.clear()
    for source, choices in options:
        if source["repo"] in duplicates:
            continue
        choices = [(t, paths) for t, paths in choices if t["repo"] not in duplicates]
        if source["type"] == "fetch":
            choices = [(t, paths) for t, paths in choices if paths] or choices
        if not choices or source["type"] == "fetch" and len(choices) > 1:
            coverage.gaps.append(
                f"{source['repo']}/{source['path']}:{source['line']} missing or ambiguous target"
            )
            continue
        if entrypoint(source):
            target, paths = choices[0]
            http[handler(target)].update(paths)
        elif source["type"] == "send":
            events[handler(source)].extend(choices)
        resolved.append((source, choices))

    def shared(source, target, paths):
        if entrypoint(source):
            matches = [paths & group for _, group in events[handler(target)] if paths & group]
            return set.intersection(*matches) if matches else set()
        if source["type"] == "send":
            return paths & http[handler(source)]
        return set()

    links = []
    for source, choices in resolved:
        kind = source["type"]
        for target, paths in choices:
            common = shared(source, target, paths)
            if (
                entrypoint(source)
                and not common
                and any(paths & group for _, group in events[handler(target)])
            ):
                coverage.gaps.append(f"{source['repo']}/{source['path']}:{source['line']} ambiguous deployments")
                paths = set()
            config = evidence[min(common or paths)] if paths else None
            if kind == "fetch":
                reason = (
                    "Shared Compose network and service port"
                    if config
                    else "Client, service and port binding unproven"
                )
            else:
                reason = (
                    "Both clients reach the same Compose broker"
                    if config
                    else "Shared broker and environment unproven"
                )
            links.append(
                dict(
                    source=source,
                    target=target,
                    configuration=config,
                    status="supported" if config else "candidate",
                    reason=reason,
                )
            )
    checkout = []
    members = set()
    for link in links:
        entry = link["source"]
        if not entrypoint(entry):
            continue
        members.add(entry["repo"])
        checkout.append(link)
        route = link["target"]
        if link["status"] == "supported":
            members.add(route["repo"])
        for event in links:
            send = event["source"]
            if send["type"] != "send" or handler(send) != handler(route):
                continue
            if link["configuration"] and event["configuration"]:
                config = link["configuration"]
                if config["path"] in support(send, event["target"], configs):
                    event = dict(event, configuration=config)
                    members.add(event["target"]["repo"])
                else:
                    coverage.gaps.append(f"{send['repo']}/{send['path']}:{send['line']} disjoint deployments")
                    event = dict(
                        event,
                        configuration=None,
                        status="candidate",
                        reason="Broker binding belongs to a different Compose project",
                    )
            if event not in checkout:
                checkout.append(event)
    return dict(
        workspace=str(root),
        repositories=[r for r in repos.values() if r],
        conflicts=conflicts,
        inventory=inventory,
        links=links,
        checkout=checkout,
        members=sorted(members),
        gaps=coverage.gaps,
    )


def changes(before, after):
    def entries(view):
        result = {repo["path"]: [repo] for repo in view["repositories"]}
        for fact in view["inventory"]:
            result[fact["repo"]].append(fact)
        for link in view["checkout"]:
            result[link["source"]["repo"]].append(link)
        return result

    old_files, new_files = before["fingerprints"], after["fingerprints"]
    for path in sorted(old_files.keys() | new_files.keys()):
        if old_files.get(path) != new_files.get(path):
            yield f"Changed scan evidence: {path}"
    if before["gaps"] != after["gaps"] or before["conflicts"] != after["conflicts"]:
        yield "Coverage changed"
    old, new = entries(before), entries(after)
    for name in sorted(old.keys() | new.keys()):
        if name not in old:
            yield f"Discovered {name}"
        elif name not in new:
            yield f"No longer visible: {name}"
        elif old[name] != new[name]:
            yield f"Updated evidence for {name}"


FRESHNESS = timedelta(seconds=30)


def refresh(root, previous=None):
    started = datetime.now(UTC)
    success = previous and previous["last_success"]
    updates = []
    try:
        if root.resolve(strict=True) != root:
            raise OSError("workspace moved")
        view = scan(root, watch=True)
    except OSError as error:
        reason = "Cannot run ripgrep executable rg" if error.filename == "rg" else "Workspace unavailable"
        view = dict(workspace=str(root), status="failed", repositories=[], checkout=[], gaps=[reason])
    else:
        if view["status"] == "current":
            success = datetime.now(UTC).isoformat()
        if previous and previous["status"] != "failed":
            updates = list(changes(previous, view))
    return dict(
        view, changes=updates, last_success=success,
        as_of=started.isoformat(), expires=(started + FRESHNESS).isoformat(),
    )


def watch(root):
    baseline = None
    recovering = False
    while True:
        view = refresh(root, baseline)
        if view["status"] == "failed":
            recovering = True
        else:
            if recovering:
                message = f"Recovered. Changes since {baseline['as_of']}" if baseline else "First scan after outage"
                view["changes"].insert(0, message)
            baseline = view
            recovering = False
        yield view


def save(file, view):
    with tempfile.NamedTemporaryFile(dir=file.parent, delete_on_close=False, mode="w") as out:
        json.dump(view, out)
        out.close()
        Path(out.name).replace(file)


def saved_markdown(file, *, terminal=False):
    data = json.loads(file.read_text())
    try:
        started = datetime.fromisoformat(data["as_of"])
        expires = datetime.fromisoformat(data["expires"])
        now = datetime.now(UTC)
        if started > now or expires - started != FRESHNESS:
            raise ValueError("Invalid snapshot interval")
        if data["last_success"] is not None or data["status"] == "current":
            success = datetime.fromisoformat(data["last_success"])
            if success > now or (data["status"] == "current" and success < started):
                raise ValueError("Invalid last success")
        output = "\n\n".join(markdown(data, terminal=terminal))
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Invalid Checkout snapshot") from error
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", "?", output)


def follow(file):
    last = None
    terminal = sys.stdout.isatty()
    while True:
        try:
            output = saved_markdown(file, terminal=terminal)
        except (OSError, ValueError):
            output = "Checkout snapshot unavailable"
        if output != last:
            print("\033[2J\033[H" if terminal else "", output, sep="", flush=True)
            last = output
        time.sleep(0.25)


def markdown(data, *, terminal=False):
    root = Path(data["workspace"])

    def safe(value):
        return re.sub(r"([\[\]()*_`])", r"\\\1", escape(value.replace("\n", " ")))

    def cite(fact):
        path = root / fact["repo"] / fact["path"]
        return f"[{fact['symbol']} ({safe(str(path.relative_to(root)))}:{fact['line']})]({path.as_uri()}#L{fact['line']})"

    yield "# Checkout"
    summary = []
    if "expires" in data:
        expired = datetime.now(UTC) >= datetime.fromisoformat(data["expires"])
        status = "expired" if expired else data["status"]
        summary = [
            f"**{status}** · Scope {safe(str(root))}",
            f"As of {data['as_of']} · Expires {data['expires']}",
            f"Last success {data['last_success'] or 'none'}",
            f"Repositories scanned: {len(data['repositories'])} · Gaps: {len(data['gaps'])}",
        ]
        if not terminal or expired or status == "failed":
            yield from summary
        if expired:
            yield "Refresh overdue. The watcher may have stopped."
            return
        if status == "failed":
            yield f"{safe(data['gaps'][0])}. Coverage unknown."
            return
        if status == "partial":
            yield "Coverage incomplete. See unresolved entries below."
        changes = ["- " + safe(change) for change in data["changes"]]
        if terminal:
            summary = changes + summary
        else:
            yield from changes
    yield "Runtime execution unverified. Members by configuration and entry point: " + (
        ", ".join(map(safe, data["members"])) or "none"
    )
    for link in data["checkout"]:
        source = link["source"]
        label = (
            f"{source['method']} {source['host']}:{source['port']}{source['value']}"
            if source["type"] == "fetch"
            else source["value"]
        )
        evidence = link["configuration"]
        suffix = f" [Compose]({(root / evidence['path']).as_uri()})" if evidence else ""
        verb = "calls" if source["type"] == "fetch" else "publishes to"
        yield f"- **{link['status']}** {cite(source)} {verb} {cite(link['target'])} via {safe(label)}. {link['reason']}.{suffix}"
    if not data["checkout"]:
        yield "No Checkout path resolved."
    if data["conflicts"] or data["gaps"]:
        yield "## Unresolved"
        for pair in data["conflicts"]:
            yield "- Conflicting copies: " + ", ".join(map(safe, pair))
        for gap in data["gaps"]:
            yield "- " + safe(gap)
    yield "## Service inventory"
    for repo in data["repositories"]:
        yield f"- {safe(repo['path'])} at {repo['revision']}" + (" (dirty)" if repo["dirty"] else "")
    for fact in data["inventory"]:
        yield f"- {cite(fact)} {fact['type']} {fact.get('method', '')} {safe(fact['value'])}"
    if terminal and summary:
        yield "\n".join(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true")
    mode.add_argument("--watch", type=Path, metavar="DIR", help="save repeated scans in a new directory")
    mode.add_argument("--follow", type=Path, metavar="DIR", help="keep a saved view open")
    mode.add_argument("--show", type=Path, metavar="DIR", help="export a saved view as Markdown")
    args = parser.parse_args()
    try:
        if args.follow or args.show:
            if args.workspace:
                parser.error("omit workspace when reading a saved view")
            if args.follow:
                try:
                    follow(args.follow / "view.json")
                except KeyboardInterrupt:
                    sys.exit(0)
            print(saved_markdown(args.show / "view.json"))
        elif not args.workspace:
            parser.error("provide a workspace to scan")
        elif args.watch:
            root = args.workspace.resolve(strict=True)
            directory = args.watch.resolve()
            if directory.is_relative_to(root):
                parser.error("choose a new directory outside the workspace")
            directory.mkdir(mode=0o700)
            print(f"Watching {root}. Run with --follow {directory} in another terminal.", flush=True)
            try:
                for view in watch(root):
                    save(directory / "view.json", view)
                    time.sleep(1)
            except KeyboardInterrupt:
                sys.exit(0)
        else:
            view = scan(args.workspace)
            print(json.dumps(view) if args.json else "\n\n".join(markdown(view)))
    except (OSError, ValueError) as error:
        parser.error(str(error))
