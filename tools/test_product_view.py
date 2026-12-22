import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tools import product_view

fixtures = Path(__file__).resolve().parents[1] / "evals/product-view"
cli = fixtures.parents[1] / "tools/product_view.py"


def git(repo, *args):
    subprocess.run(
        ["git", "-C", repo, "-c", "user.name=Fixture", "-c", "user.email=fixture", *args],
        check=True,
    )


class ProductView(unittest.TestCase):
    advertisement = "    environment:\n      KAFKA_ADVERTISED_LISTENERS: PLAINTEXT://broker:9092\n"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("web", "orders", "unrelated", "worker"):
            repo = self.root / name
            shutil.copytree(fixtures / name, repo)
            git(repo, "init", "-q")
            git(repo, "add", ".")
            git(repo, "commit", "-qm", "fixture")
        self.compose = self.root / "compose.yaml"
        self.binding = (fixtures / "deployment.yaml").read_text()
        self.client = self.root / "web/client.ts"

    def scan(self):
        return json.loads(subprocess.check_output([sys.executable, cli, self.root, "--json"]))

    def test_original(self):
        data = self.scan()
        self.assertEqual(len(data["repositories"]), 4)
        self.assertEqual(len(data["links"]), 3)
        self.assertEqual({link["status"] for link in data["links"]}, {"candidate"})
        self.assertEqual(
            [link["target"]["symbol"] for link in data["checkout"]], ["create_order", "dispatch"]
        )
        self.assertEqual(data["members"], ["web"])
        self.assertFalse(data["gaps"])

    def configure_kafka(self):
        for name in ["orders/api.py", "worker/process.py"]:
            file = self.root / name
            file.write_text(
                "import os\n"
                + file.read_text()
                .replace(
                    "KafkaProducer()",
                    'KafkaProducer(bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"])',
                )
                .replace(
                    'KafkaConsumer("order.created")',
                    'KafkaConsumer("order.created", bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"])',
                )
            )
            git(file.parent, "commit", "-qam", "Configure Kafka")

    def assert_endpoints(self, data):
        endpoints = [link[end] for link in data["checkout"] for end in ("source", "target")]
        expected = [
            ("web", "client.ts", 2),
            ("orders", "api.py", 6),
            ("orders", "api.py", 8),
            ("worker", "process.py", 4),
        ]
        self.assertEqual([(e["repo"], e["path"], e["line"]) for e in endpoints], expected)
        for endpoint in endpoints:
            repo = self.root / endpoint["repo"]
            revision = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True)
            self.assertEqual(endpoint["revision"], revision.strip())
            content = (repo / endpoint["path"]).read_bytes()
            self.assertEqual(endpoint["digest"], sha256(content).hexdigest())
            self.assertFalse(endpoint["dirty"])

    def test_competing_stacks(self):
        self.configure_kafka()
        self.compose.write_text(self.binding.split("  worker:")[0])
        (self.root / "docker-compose.yml").write_text(self.binding)
        git(self.root / "worker", "remote", "add", "origin", "https://example.org/worker")
        for name in ("worker", "orders"):
            shutil.copytree(self.root / name, self.root / f"aaa-{name}")
        (self.root / "compose.yml").write_text(
            "services:\n  dev:\n    build: ./aaa-worker\n  other:\n    build: ./unrelated\n"
        )
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual(data["members"], ["orders", "web", "worker"])
        self.assertEqual(
            [link["configuration"]["path"] for link in data["checkout"]], ["docker-compose.yml"] * 2
        )
        self.assertIn("aaa-orders", {item["repo"] for item in data["inventory"]})
        (self.root / "docker-compose.yaml").write_text(self.binding.replace("./orders", "./aaa-orders"))
        data = self.scan()
        self.assertFalse(data["checkout"])
        self.assertTrue(data["gaps"])

    def test_hostname_overrides(self):
        self.configure_kafka()
        for name, extra, expected in [
            ("worker", '["broker=127.0.0.1"]', ["supported", "candidate"]),
            ("orders", '{"BROKER": "127.0.0.1"}', ["supported", "candidate"]),
            ("web", '["orders:127.0.0.1"]', ["candidate", "supported"]),
            ("web", '{"orders": "192.0.2.1"}', ["candidate", "supported"]),
            ("worker", '["other=127.0.0.1"]', ["supported", "supported"]),
            ("worker", '["${DEST:-broker}=127.0.0.1"]', ["supported", "candidate"]),
            ("orders", '["${DEST:-broker}:127.0.0.1"]', ["supported", "candidate"]),
            ("web", '["${DEST:-orders}=127.0.0.1"]', ["candidate", "supported"]),
            ("web", '{"${DEST}": "127.0.0.1"}', ["candidate", "supported"]),
        ]:
            with self.subTest(name=name, extra=extra):
                build = f"build: ./{name}"
                self.compose.write_text(self.binding.replace(build, f"{build}\n    extra_hosts: {extra}"))
                data = self.scan()
                self.assertEqual([edge["status"] for edge in data["checkout"]], expected)
                self.assertEqual("worker" in data["members"], "candidate" not in expected)

    def test_unrelated_compose_settings_preserve_links(self):
        self.configure_kafka()
        config = self.binding.removesuffix(self.advertisement)
        config = config.replace("    build:", "    restart: unless-stopped\n    build:")
        config = config.replace("    environment:", "    environment:\n      LOG_LEVEL: info")
        config += "    restart: unless-stopped\n    environment: [LOG_LEVEL=info, KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://broker:9092]\n"
        self.compose.write_text(config)
        data = self.scan()
        self.assertEqual([edge["status"] for edge in data["checkout"]], ["supported"] * 2)
        self.assertEqual(data["members"], ["orders", "web", "worker"])

    def test_inactive_profiles_preserve_configured_copy(self):
        self.configure_kafka()
        git(self.root / "web", "remote", "add", "origin", "https://example.org/web")
        shutil.copytree(self.root / "web", self.root / "aaa-web")
        self.compose.write_text(self.binding + "  debug:\n    image: busybox\n    profiles: [debug]\n")
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual([e["status"] for e in data["checkout"]], ["supported"] * 2)
        self.assertEqual(data["members"], ["orders", "web", "worker"])

    def test_unresolved_inactive_build_preserves_active_links(self):
        self.configure_kafka()
        git(self.root / "web", "remote", "add", "origin", "https://example.org/web")
        shutil.copytree(self.root / "web", self.root / "aaa-web")
        for setting, build in [
            ("profiles: [debug]", "${DEBUG_DIR:-./debug}"),
            ("scale: 0", '{context: "${DEBUG_DIR}"}'),
            ("deploy: {replicas: 0}", "../outside"),
        ]:
            with self.subTest(setting=setting):
                self.compose.write_text(self.binding + f"  debug:\n    {setting}\n    build: {build}\n")
                data = self.scan()
                self.assert_endpoints(data)
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported"] * 2)
                self.assertTrue(any("unresolved inactive build" in gap for gap in data["gaps"]))

    def test_unsupported_destination_settings(self):
        self.configure_kafka()
        for name, host, expected in [
            ("worker", "broker", ["supported", "candidate"]),
            ("orders", "broker", ["supported", "candidate"]),
            ("web", "orders", ["candidate", "supported"]),
        ]:
            for key in ("links", "external_links"):
                with self.subTest(name=name, key=key):
                    build = f"build: ./{name}"
                    config = self.binding.replace(build, f'{build}\n    {key}: ["other:{host}"]')
                    self.compose.write_text(config + "  other:\n    image: nginx\n")
                    data = self.scan()
                    self.assertEqual([edge["status"] for edge in data["checkout"]], expected)
                    self.assertNotIn("worker", data["members"])
                    for edge in data["links"]:
                        if edge["source"]["type"] == "fetch":
                            self.assertEqual(edge["status"], expected[0])

    def test_client_hostname_collisions(self):
        self.configure_kafka()
        for name, hostname, expected in [
            ("worker", "broker", ["supported", "candidate"]),
            ("orders", "BROKER.", ["supported", "candidate"]),
            ("web", "orders", ["candidate", "supported"]),
            ("worker", "${HOST}", ["supported", "candidate"]),
            ("web", "frontend", ["supported", "supported"]),
        ]:
            with self.subTest(name=name, hostname=hostname):
                build = f"build: ./{name}"
                self.compose.write_text(self.binding.replace(build, f"{build}\n    hostname: {hostname}"))
                data = self.scan()
                self.assertEqual([edge["status"] for edge in data["checkout"]], expected)
                self.assertEqual("worker" in data["members"], "candidate" not in expected)
                for link in data["links"]:
                    if link["source"]["type"] == "fetch":
                        self.assertEqual(link["status"], expected[0])

    def test_broker_startup_overrides(self):
        self.configure_kafka()
        for override in ['entrypoint: ["sleep", "infinity"]', "command: sleep infinity",
                         "entrypoint: ''", "command: []"]:
            with self.subTest(override=override):
                self.compose.write_text(self.binding + f"    {override}\n")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
                self.assertNotIn("worker", data["members"])

    def test_bootstrap_environment_mutation(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        key = 'os.environ["KAFKA_BOOTSTRAP_SERVERS"]'
        for filename, statement in [
            ("worker/process.py", "consumer ="),
            ("orders/api.py", "producer ="),
        ]:
            file = self.root / filename
            original = file.read_text()
            for mutation in [
                f'{key} = "localhost:9092"',
                f"del {key}",
                'os.environ.update(KAFKA_BOOTSTRAP_SERVERS="localhost:9092")',
                'os.environ.update({"KAFKA_BOOTSTRAP_SERVERS": "other:9092"})',
                "os.environ.update(**unknown)",
                "os.environ.clear()",
                'from os import environ; environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"',
                'from os import environ as env; env.update(KAFKA_BOOTSTRAP_SERVERS="other:9092")',
                'import os as system; del system.environ["KAFKA_BOOTSTRAP_SERVERS"]',
                'env = os.environ; env.pop("KAFKA_BOOTSTRAP_SERVERS")',
                'system = os; system.environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"',
                'system = os; alias = system; alias.environ.clear()',
                'system = os; env = system.environ; del env["KAFKA_BOOTSTRAP_SERVERS"]',
                'configure(os)',
                'configure(os.environ)',
                'set_env = os.environ.update; set_env(KAFKA_BOOTSTRAP_SERVERS="other:9092")',
                'env = os.environ; remove = env.pop; remove("KAFKA_BOOTSTRAP_SERVERS")',
                'configure(os.environ.__setitem__)',
            ]:
                with self.subTest(filename=filename, mutation=mutation):
                    indent = "    " if filename.startswith("worker") else ""
                    file.write_text(original.replace(statement, f"{mutation}\n{indent}{statement}"))
                    data = self.scan()
                    self.assertEqual(
                        [edge["status"] for edge in data["checkout"]], ["supported", "candidate"]
                    )
                    self.assertNotIn("worker", data["members"])
            file.write_text(original + f"\ndef unrelated():\n    del {key}\n")
            self.assertIn("worker", self.scan()["members"])
            file.write_text(original.replace(statement, 'os.environ.update(LOG_LEVEL="info"); ' + statement))
            self.assertIn("worker", self.scan()["members"])
            file.write_text(original)

    def test_class_body_bootstrap_mutation(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        override = 'os.environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"'
        for filename, statement in [("orders/api.py", "producer ="), ("worker/process.py", "consumer =")]:
            path = self.root / filename
            original = path.read_text()
            for body, bound in [
                (override, False),
                ("class Nested:\n        env = os.environ\n        env.clear()", False),
                ("os.environ.update(LOG_LEVEL='info')", True),
                (f"def unused(self):\n        {override}", True),
            ]:
                with self.subTest(filename=filename, body=body):
                    path.write_text(original.replace("import os\n", f"import os\nclass Settings:\n    {body}\n"))
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]],
                                     ["supported", "supported" if bound else "candidate"])
                    self.assertEqual("worker" in data["members"], bound)
            helper = f"def configure():\n    class Settings:\n        {override}\n"
            path.write_text(helper + original.replace(statement, "configure(); " + statement))
            self.assertEqual([e["status"] for e in self.scan()["checkout"]], ["supported", "candidate"])
            path.write_text(original)

    def test_class_environment_aliases(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        for filename in ("orders/api.py", "worker/process.py"):
            path = self.root / filename
            original = path.read_text()
            for body, use, bound in [
                ("env = os.environ", 'Settings.env["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"', False),
                ("env = os.environ", 'Alias = Settings\nAlias.env["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"', False),
                ("env = os.environ", 'settings = Settings()\nsettings.env["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"', False),
                ("env = os.environ\n    def reset(self): self.env.clear()", "Settings().reset()", False),
                ("env = os.environ\n    @classmethod\n    def reset(cls): cls.env.clear()", "Settings.reset()", False),
                ("from os import environ as env", 'del Settings.env["KAFKA_BOOTSTRAP_SERVERS"]', False),
                ("system = os", "Settings.system.environ.clear()", False),
                ("env: dict = os.environ", "alias = Settings.env\nalias.update(KAFKA_BOOTSTRAP_SERVERS='other:9092')", False),
                ("class Nested:\n        env = os.environ", "Settings.Nested.env.pop('KAFKA_BOOTSTRAP_SERVERS')", False),
                ("env = os.environ", "Settings.env.update(LOG_LEVEL='info')", True),
                ("env = os.environ", "def unused(): Settings.env.clear()", True),
            ]:
                with self.subTest(filename=filename, body=body, use=use):
                    settings = f"import os\nclass Settings:\n    {body}\n{use}\n"
                    path.write_text(original.replace("import os\n", settings))
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]],
                                     ["supported", "supported" if bound else "candidate"])
                    self.assertEqual("worker" in data["members"], bound)
                    if not bound:
                        self.assertTrue(any("unresolved Kafka bootstrap" in gap for gap in data["gaps"]))
            path.write_text(original)

    def test_called_bootstrap_helper(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        helper = """def set_broker():
    os.environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"
def configure():
    if retry:
        configure()
    set_broker()
def inspect_settings():
    if retry:
        inspect_settings()
class Settings:
    @staticmethod
    def configure():
        os.environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"
    @classmethod
    def override(cls):
        os.environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"
    @classmethod
    def prepare(settings, /):
        settings.override()
    @classmethod
    def initialize(cls):
        apply = cls.configure
        apply()
    def apply(self):
        self.update()
    def update(self):
        os.environ["KAFKA_BOOTSTRAP_SERVERS"] = "other:9092"
"""
        for filename, statement in [("orders/api.py", "producer ="), ("worker/process.py", "consumer =")]:
            path = self.root / filename
            original = path.read_text()
            for invocation, bound in [
                ("", True), ("inspect_settings(); ", True),
                ("set_broker(); ", False), ("configure(); ", False),
                ("prepare = configure; prepare(); ", False),
                ("prepare = inspect_settings; prepare(); ", True),
                ("Settings.configure(); ", False),
                ("prepare = Settings.configure; prepare(); ", False),
                ("Settings.override(); ", False),
                ("prepare = Settings.override; prepare(); ", False),
                ("Settings.prepare(); ", False),
                ("setup = Settings.initialize; setup(); ", False),
                ("Settings().update(); ", False),
                ("settings = Settings(); settings.apply(); ", False),
                ("setup = Settings().apply; setup(); ", False),
            ]:
                with self.subTest(filename=filename, invocation=invocation):
                    source = original.replace("import os\n", "import os\n" + helper)
                    path.write_text(source.replace(statement, invocation + statement))
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]],
                                     ["supported", "supported" if bound else "candidate"])
                    self.assertEqual("worker" in data["members"], bound)
            path.write_text(original)

    def test_bootstrap_helper_uses_defining_scope(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        for filename, function in [("orders/api.py", "create_order"), ("worker/process.py", "dispatch")]:
            path = self.root / filename
            original = path.read_text()
            source = original
            if function == "create_order":
                line = next(line for line in source.splitlines() if line.startswith("producer ="))
                source = source.replace(line + "\n", "").replace("    producer.send", f"    {line}\n    producer.send")
            for key in ("KAFKA_BOOTSTRAP_SERVERS", "LOG_LEVEL"):
                with self.subTest(function=function, key=key):
                    helper = f"""def configure():
    set_broker()
def set_broker():
    os.environ["{key}"] = "other:9092"
"""
                    path.write_text(helper + source.replace(
                        f"def {function}():", f"def {function}(set_broker=None):\n    configure()"
                    ))
                    data = self.scan()
                    bound = key == "LOG_LEVEL"
                    self.assertEqual([e["status"] for e in data["checkout"]],
                                     ["supported", "supported" if bound else "candidate"])
                    self.assertEqual("worker" in data["members"], bound)
            path.write_text(original)

    def test_client_security_protocol(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        for filename in ("orders/api.py", "worker/process.py"):
            path = self.root / filename
            original = path.read_text()
            for protocol, status in [('"SSL"', "candidate"), ("setting", "candidate"), ('"PLAINTEXT"', "supported")]:
                with self.subTest(filename=filename, protocol=protocol):
                    path.write_text(original.replace("bootstrap_servers=", f"security_protocol={protocol}, bootstrap_servers="))
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]], ["supported", status])
                    self.assertEqual("worker" in data["members"], status == "supported")
            path.write_text(original)

    def test_broker_advertisement(self):
        self.configure_kafka()
        self.compose.write_text(self.binding.removesuffix(self.advertisement))
        data = self.scan()
        self.assertEqual([link["status"] for link in data["checkout"]], ["supported", "candidate"])
        self.assertNotIn("worker", data["members"])

    def test_compose_override(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        override = self.root / "compose.override.yaml"
        override.write_text("services: {worker: {network_mode: none}}\n")
        data = self.scan()
        self.assertNotIn("worker", data["members"])
        self.assertTrue(any(override.name in gap and "unresolved" in gap for gap in data["gaps"]))
        override.unlink()
        self.assertIn("worker", self.scan()["members"])

    def test_ignored_compose_override(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        (self.root / ".gitignore").write_text("*.override.*\n")
        for name in ("compose.override.yaml", "compose.override.yml",
                     "docker-compose.override.yaml", "docker-compose.override.yml"):
            with self.subTest(name=name):
                override = self.root / name
                override.write_text("services: {worker: {network_mode: none}}\n")
                data = self.scan()
                self.assertNotIn("worker", data["members"])
                self.assertIn("compose.yaml: unresolved Compose override", data["gaps"])
                self.assertNotIn(name, json.dumps(data))
                override.unlink()

    def test_definition_default_changes_subscription(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for statement in (
            "def unused(value=consumer.unsubscribe()): pass",
            "async def unused(*, value=consumer.close()): pass",
            "unused = lambda value=consumer.unsubscribe(): None",
            "cancel = consumer.unsubscribe\n    unused = lambda *, value=cancel(): None",
            "def cancel(): consumer.unsubscribe()\n    def unused(value=cancel()): pass",
            "def cancel(fn=consumer.unsubscribe): fn()\n    cancel()",
            "async def unused(*, client=consumer): client.close()",
            "cancel = lambda *, fn=consumer.unsubscribe: fn()\n    cancel()",
            "def reset(): consumer.unsubscribe()\n    def cancel(fn=reset): fn()\n    cancel()",
        ):
            with self.subTest(statement=statement):
                worker.write_text(source.replace("    for message", f"    {statement}\n    for message"))
                data = self.scan()
                self.assertNotIn("worker", data["members"])
                self.assertTrue(any("unresolved subscribe" in gap for gap in data["gaps"]))
        setup = source.split("    for message")[0]
        poll = setup + """    consumer.poll(
        timeout_ms=(lambda unused=consumer.unsubscribe(): 1000)()
    )
"""
        module_default = """
def reset():
    os.environ.update(KAFKA_BOOTSTRAP_SERVERS="other:9092")
def configure(fn=reset): fn()
configure()
dispatch()
"""
        for changed in (poll, source + module_default):
            worker.write_text(changed)
            data = self.scan()
            self.assertNotIn("worker", data["members"])
            self.assertTrue(any("unresolved subscribe" in gap for gap in data["gaps"]))
        for read in (source, setup + "    consumer.poll()\n"):
            worker.write_text(read + "    def unused(value=consumer.unsubscribe()): pass\n")
            self.assertIn("worker", self.scan()["members"])

    def test_kafka_default_evidence(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        source = api.read_text()
        for params in ("client=producer", "*, client=KafkaProducer()"):
            api.write_text(source.replace("create_order()", f"create_order({params})")
                           .replace("producer.send", "client.send"))
            data = self.scan()
            self.assertEqual(data["members"], ["orders", "web"])
            self.assertTrue(any("unresolved Kafka evidence" in gap for gap in data["gaps"]))
        api.write_text(source + "\nunused = lambda value=producer: value\n")
        self.assertNotIn("worker", self.scan()["members"])
        api.write_text(source + "\nunused = lambda value=None: value\n")
        self.assertIn("worker", self.scan()["members"])

    def test_definition_default_changes_bootstrap(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        default = 'os.environ.update(KAFKA_BOOTSTRAP_SERVERS="other:9092")'
        api.write_text(api.read_text().replace("producer =", f"def unused(value={default}): pass\nproducer ="))
        data = self.scan()
        self.assertNotIn("worker", data["members"])
        self.assertTrue(any("unresolved Kafka bootstrap" in gap for gap in data["gaps"]))

    def test_uncertain_python_bindings(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        source = api.read_text()
        for assignment, kind in [("producer =", "send"), ("app =", "route")]:
            with self.subTest(assignment=assignment):
                line = next(line for line in source.splitlines() if line.startswith(assignment))
                api.write_text(source.replace(line, f"try:\n    {line}\nexcept Exception:\n    raise"))
                data = self.scan()
                self.assertNotIn("worker", data["members"])
                self.assertTrue(any(g.startswith("orders/api.py:") and f"unresolved {kind}" in g for g in data["gaps"]))
        api.write_text(source.replace("    producer.send", "    snapshots = [producer for producer in ()]\n    producer.send"))
        data = self.scan()
        self.assertTrue("worker" in data["members"] or any("unresolved send" in g for g in data["gaps"]))

    def test_help_runtime(self):
        help_text = subprocess.check_output([sys.executable, cli, "--help"], text=True)
        self.assertIn("Python 3.14.7", " ".join(help_text.split()))

    def test_explicit_broker_listeners(self):
        self.configure_kafka()
        for environment, status in [
            ('{KAFKA_LISTENERS: "PLAINTEXT://:9094"}', "candidate"),
            ('["KAFKA_LISTENERS=PLAINTEXT://localhost:9092"]', "candidate"),
            ('["KAFKA_LISTENERS=${UNKNOWN}"]', "candidate"),
            ('{KAFKA_ADVERTISED_LISTENERS: "PLAINTEXT://other:9092"}', "candidate"),
            ('["KAFKA_LISTENERS=PLAINTEXT://:9092"]', "supported"),
            ('{KAFKA_LISTENER_SECURITY_PROTOCOL_MAP: "PLAINTEXT:SSL"}', "candidate"),
            ('["KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=${UNKNOWN}"]', "candidate"),
            ('["KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=PLAINTEXT:PLAINTEXT,PLAINTEXT:SSL"]', "candidate"),
            ('["KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=PLAINTEXT:PLAINTEXT,CONTROLLER:PLAINTEXT"]', "supported"),
            ("{KAFKA_PROCESS_ROLES: controller}", "candidate"),
            ('["KAFKA_PROCESS_ROLES=controller"]', "candidate"),
            ('["KAFKA_PROCESS_ROLES=${UNKNOWN}"]', "candidate"),
            ("{KAFKA_PROCESS_ROLES: broker}", "supported"),
            ('["KAFKA_PROCESS_ROLES=controller,broker"]', "supported"),
            ('["${SETTING:-KAFKA_LISTENERS}=PLAINTEXT://localhost:9092"]', "candidate"),
            ('["${SETTING:-KAFKA_PROCESS_ROLES}=controller"]', "candidate"),
            ('{"${SETTING}": "PLAINTEXT://other:9092"}', "candidate"),
        ]:
            with self.subTest(environment=environment):
                if "KAFKA_ADVERTISED_LISTENERS" not in environment:
                    if environment.startswith("["):
                        environment = '["KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://broker:9092", ' + environment[1:]
                    else:
                        environment = '{KAFKA_ADVERTISED_LISTENERS: "PLAINTEXT://broker:9092", ' + environment[1:]
                config = self.binding.removesuffix(self.advertisement)
                self.compose.write_text(config + f"    environment: {environment}\n")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported", status])
                self.assertEqual("worker" in data["members"], status == "supported")

    def test_uncertain_client_environment_keys(self):
        self.configure_kafka()
        original = "environment:\n      KAFKA_BOOTSTRAP_SERVERS: broker:9092"
        replacement = ('environment: ["KAFKA_BOOTSTRAP_SERVERS=broker:9092", '
                       '"${SETTING:-KAFKA_BOOTSTRAP_SERVERS}=other:9092"]')
        for name in ("worker", "orders"):
            with self.subTest(name=name):
                prefix, service = self.binding.split(f"  {name}:\n")
                self.compose.write_text(prefix + f"  {name}:\n" + service.replace(original, replacement, 1))
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
                self.assertNotIn("worker", data["members"])

    def test_unresolved_client_bootstrap_preserves_http_and_builds(self):
        self.configure_kafka()
        for name in ("orders", "worker"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        for name in ("orders", "worker"):
            for env in (' ["KAFKA_BOOTSTRAP_SERVERS=${BROKER}"]', "\n      KAFKA_BOOTSTRAP_SERVERS: ${BROKER}"):
                with self.subTest(name=name, env=env):
                    prefix, service = self.binding.split(f"  {name}:\n")
                    service = service.replace("environment:\n      KAFKA_BOOTSTRAP_SERVERS: broker:9092",
                                              "environment:" + env, 1)
                    self.compose.write_text(prefix + f"  {name}:\n" + service)
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
                    self.assertEqual([e["target"]["repo"] for e in data["checkout"]], ["orders", "worker"])
                    self.assertEqual(data["members"], ["orders", "web"])

    def test_nondefault_broker_port_requires_listener(self):
        self.configure_kafka()
        config = self.binding.replace("9092", "9999")
        listener = "      KAFKA_LISTENERS: PLAINTEXT://broker:9999\n"
        bare = self.binding.removesuffix(self.advertisement).replace("9092", "9999")
        for deployment, status in [
            (bare, "candidate"),
            (config, "candidate"),
            (bare + "    environment:\n" + listener, "candidate"),
            (config + listener, "supported"),
        ]:
            with self.subTest(deployment=deployment):
                self.compose.write_text(deployment)
                data = self.scan()
                self.assertEqual([edge["status"] for edge in data["checkout"]], ["supported", status])
                self.assertEqual("worker" in data["members"], status == "supported")

    def test_named_network_declarations(self):
        self.configure_kafka()
        for attachment in ["[back]", "{back: {}}"]:
            config = self.binding.replace("    build:", f"    networks: {attachment}\n    build:")
            config += f"    networks: {attachment}\n"
            self.compose.write_text(config)
            data = self.scan()
            self.assertTrue(data["gaps"])
            self.assertEqual([edge["status"] for edge in data["checkout"]], ["candidate"] * 2)
            self.assertEqual(data["members"], ["web"])
            self.compose.write_text(config + "networks:\n  back: {}\n")
            self.assertEqual(self.scan()["members"], ["orders", "web", "worker"])

    def test_network_options_limit_evidence(self):
        self.configure_kafka()
        disabled = '{driver: bridge, driver_opts: {com.docker.network.bridge.enable_icc: "false"}}'
        for spec, status in [
            (disabled, "candidate"),
            ("{driver: custom}", "candidate"),
            ("{external: true}", "candidate"),
            ("{driver: bridge}", "supported"),
        ]:
            with self.subTest(spec=spec):
                self.compose.write_text(self.binding + f"networks:\n  default: {spec}\n")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], [status] * 2)
                self.assertEqual("worker" in data["members"], status == "supported")
        config = self.binding.replace("./worker", "./worker\n    networks: [back]")
        self.compose.write_text(config + f"    networks: [default, back]\nnetworks:\n  back: {disabled}\n")
        self.assertEqual([e["status"] for e in self.scan()["checkout"]], ["supported", "candidate"])
        self.compose.write_text(self.binding.replace("./web", "./web\n    networks: {default: {priority: 1}}"))
        self.assertEqual([e["status"] for e in self.scan()["checkout"]], ["candidate", "supported"])

    def test_alias_on_unsupported_network(self):
        self.configure_kafka()
        for client, alias, expected in [
            ("worker", "broker", ["supported", "candidate"]),
            ("orders", "broker", ["supported", "candidate"]),
            ("web", "orders", ["candidate", "supported"]),
        ]:
            for attachment, declaration in [("{priority: 1}", "{}"), ("{}", "{external: true}")]:
                with self.subTest(client=client, attachment=attachment):
                    build = f"build: ./{client}"
                    config = self.binding.replace(
                        build, f"{build}\n    networks: {{default: {{}}, back: {attachment}}}"
                    )
                    self.compose.write_text(config + f"""  other:
    image: nginx
    networks:
      back:
        aliases: [{alias}]
networks:
  back: {declaration}
""")
                    data = self.scan()
                    self.assertEqual([edge["status"] for edge in data["checkout"]], expected)
                    self.assertNotIn("worker", data["members"])

    def test_container_name_ownership(self):
        self.configure_kafka()
        for host, expected in [
            ("broker", ["supported", "candidate"]),
            ("orders", ["candidate", "supported"]),
        ]:
            for network in ("default", "back"):
                with self.subTest(host=host, network=network):
                    self.compose.write_text(self.binding + f"""  other:
    image: nginx
    container_name: {host}
    networks: [{network}]
networks:
  back: {{}}
""")
                    data = self.scan()
                    statuses = expected if network == "default" else ["supported"] * 2
                    self.assertEqual([e["status"] for e in data["checkout"]], statuses)
                    self.assertEqual("worker" in data["members"], network == "back")

    def test_isolated_service(self):
        self.configure_kafka()
        for name in ("web", "orders", "worker"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        for name, expected in [
            ("broker", ["supported", "candidate"]),
            ("worker", ["supported", "candidate"]),
            ("orders", ["candidate", "candidate"]),
            ("web", ["candidate", "supported"]),
        ]:
            peer = "web" if name == "orders" else "orders"
            for mode in ("none", "host", f"service:{peer}", "container:external"):
                with self.subTest(name=name, mode=mode):
                    key = f"  {name}:\n"
                    self.compose.write_text(self.binding.replace(key, key + f"    network_mode: {mode}\n"))
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]], expected)
                    self.assertNotIn("worker", data["members"])
                    self.assert_endpoints(data)
        for mode in ("service:orders", "container:external"):
            with self.subTest(sidecar=mode):
                self.compose.write_text(self.binding + f"  sidecar:\n    image: busybox\n    network_mode: {mode}\n")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "supported"])
                self.assert_endpoints(data)
                self.assertTrue(any("unresolved network mode" in gap for gap in data["gaps"]))

    def test_disabled_services_cannot_support_links(self):
        self.configure_kafka()
        for name in ("web", "orders", "worker"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        for name, expected in [
            ("web", ["candidate", "supported"]),
            ("orders", ["candidate", "candidate"]),
            ("worker", ["supported", "candidate"]),
            ("broker", ["supported", "candidate"]),
        ]:
            for setting in ("scale: 0", "deploy: {replicas: 0}", "profiles: [debug]"):
                with self.subTest(name=name, setting=setting):
                    key = f"  {name}:\n"
                    self.compose.write_text(self.binding.replace(key, key + f"    {setting}\n"))
                    data = self.scan()
                    self.assertEqual([e["status"] for e in data["checkout"]], expected)
                    self.assertNotIn("worker", data["members"])
                    self.assert_endpoints(data)

    def test_service_name_ownership(self):
        self.configure_kafka()
        for client, host, expected in [
            ("web", "ORDERS", ["candidate", "supported"]),
            ("orders", "BROKER", ["supported", "candidate"]),
            ("worker", "Broker.", ["supported", "candidate"]),
        ]:
            for network, setting, conflict in [
                ("default", "scale: 1", True),
                ("back", "deploy: {replicas: 1}", True),
                ("isolated", "scale: 1", False),
                ("default", "scale: 0", False),
                ("default", "deploy: {replicas: 0}", False),
            ]:
                with self.subTest(client=client, network=network, setting=setting):
                    build = f"build: ./{client}"
                    config = self.binding.replace(build, f"{build}\n    networks: [default, back]")
                    self.compose.write_text(config + f"""  {host}:
    image: nginx
    {setting}
    networks: [{network}]
    container_name: unrelated
networks:
  back: {{}}
  isolated: {{}}
""")
                    data = self.scan()
                    statuses = expected if conflict else ["supported"] * 2
                    self.assertEqual([e["status"] for e in data["checkout"]], statuses)
                    self.assertEqual("worker" in data["members"], not conflict)

    def test_network_alias_ownership(self):
        self.configure_kafka()
        for network, alias, expected in [
            ("default", "broker", ["supported", "candidate"]),
            ("default", "orders", ["candidate", "supported"]),
            ("isolated", "broker", ["supported", "supported"]),
            ("isolated", "orders", ["supported", "supported"]),
        ]:
            with self.subTest(network=network, alias=alias):
                self.compose.write_text(self.binding + f"""  other:
    image: nginx
    networks:
      {network}:
        aliases: [{alias}]
networks:
  isolated: {{}}
""")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], expected)
                self.assertEqual("worker" in data["members"], "candidate" not in expected)

    def test_broker_identity(self):
        self.configure_kafka()
        for config in [
            self.binding.split("  broker:")[0].replace("broker:9092", "orders:8000"),
            self.binding.replace("apache/kafka", "nginx"),
        ]:
            self.compose.write_text(config)
            data = self.scan()
            self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
            self.assertIsNone(data["checkout"][1]["configuration"])
            self.assertNotIn("worker", data["members"])

    def test_compose_tcp_targets(self):
        self.configure_kafka()
        long_http = self.binding.replace(
            'expose: ["8000"]', 'ports: [{target: 8000, published: "8080"}]'
        ).replace('["9092"]', '["9092/tcp"]')
        long_kafka = self.binding.replace(
            'expose: ["9092"]', 'ports: [{target: 9092, published: "9093", protocol: tcp}]'
        ).replace('["8000"]', '["8000/tcp"]')
        for config, expected in [
            (long_http, ["supported", "supported"]),
            (long_kafka, ["supported", "supported"]),
            (long_http.replace("/tcp", "/udp"), ["supported", "candidate"]),
            (long_kafka.replace("protocol: tcp", "protocol: udp"), ["supported", "candidate"]),
            (long_http.replace("8000", "8001").replace("8080", "8000"), ["candidate", "supported"]),
            (long_kafka.replace("/tcp", "/udp"), ["candidate", "supported"]),
        ]:
            with self.subTest(config=config):
                self.compose.write_text(config)
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], expected)
                self.assertFalse(data["gaps"])

    def test_invalid_compose_port_forms(self):
        self.configure_kafka()
        for port in ("8000", "9092"):
            for template in [
                'expose: ["19092:PORT"]',
                'expose: [{target: PORT}]',
                'ports: ["bad:PORT"]',
                'ports: ["999.0.0.1:8080:PORT"]',
                'ports: [{target: PORT, published: "65536"}]',
                'ports: [{target: PORT, host_ip: invalid}]',
                'ports: ["8080:PORT/"]',
                'ports: [{target: PORT, protocol: bogus}]',
                'ports: ["8080:0"]',
            ]:
                with self.subTest(port=port, template=template):
                    config = self.binding.replace(f'expose: ["{port}"]', template.replace("PORT", port))
                    self.compose.write_text(config)
                    data = self.scan()
                    self.assertTrue(data["gaps"])
                    self.assertEqual(data["members"], ["web"])
                    self.assertFalse(any(edge["configuration"] for edge in data["checkout"]))
        self.compose.write_text(
            self.binding.replace('expose: ["8000"]', 'ports: ["127.0.0.1:8080:8000/tcp"]')
            .replace('expose: ["9092"]', 'ports: ["[::1]:19092:9092"]')
        )
        self.assertEqual(self.scan()["members"], ["orders", "web", "worker"])

    def test_loopback_services(self):
        self.configure_kafka()
        client = self.client.read_text()
        for host in ("localhost", "127.0.0.2"):
            self.client.write_text(client.replace("orders:8000", f"{host}:8000"))
            self.compose.write_text(self.binding.replace("  orders:", f"  {host}:"))
            data = self.scan()
            self.assertEqual(data["checkout"][0]["status"], "candidate")
            self.assertEqual(data["members"], ["web"])
            self.client.write_text(client)
            self.compose.write_text(self.binding.replace("broker:", f"{host}:"))
            data = self.scan()
            self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
            self.assertNotIn("worker", data["members"])

    def test_broker_bridges_networks(self):
        self.configure_kafka()
        config = self.binding.replace("./worker", "./worker\n    networks: [back]")
        config += "    networks: [default, back]\nnetworks:\n  back: {}\n"
        for host, status in [("broker", "candidate"), ("", "supported"), ("0.0.0.0", "supported")]:
            listener = f"      KAFKA_LISTENERS: PLAINTEXT://{host}:9092\n"
            self.compose.write_text(config.replace("    networks: [default, back]", listener + "    networks: [default, back]"))
            self.assertEqual([e["status"] for e in self.scan()["checkout"]], ["supported", status])
        for networks, status in [
            ("default, back", "supported"),
            ("default", "candidate"),
            ("back", "candidate"),
        ]:
            self.compose.write_text(config.replace("default, back", networks))
            data = self.scan()
            self.assertEqual([link["status"] for link in data["checkout"]], ["supported", status])
            self.assertEqual("worker" in data["members"], status == "supported")
        self.compose.write_text(config.replace("./web", "./web\n    networks: [back]"))
        self.assertEqual(self.scan()["checkout"][0]["status"], "candidate")

    def test_named_broker_resolution(self):
        self.configure_kafka()
        config = self.binding + "      KAFKA_LISTENERS: PLAINTEXT://broker:9092\n"
        for setting, status in [
            ("extra_hosts: [BROKER=127.0.0.1]", "candidate"),
            ("extra_hosts: {broker: 127.0.0.1}", "candidate"),
            ("dns: [127.0.0.1]", "candidate"),
            ("extra_hosts: {other: 127.0.0.1}", "supported"),
        ]:
            with self.subTest(setting=setting):
                self.compose.write_text(config + f"    {setting}\n")
                self.assertEqual([e["status"] for e in self.scan()["checkout"]], ["supported", status])

    def test_lexical_ownership(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        source = api.read_text()
        for prefix in ["    def helper():\n        ", "    pass\ndef create_order():\n    "]:
            api.write_text(source.replace("    producer.send", prefix + "producer.send"))
            data = self.scan()
            self.assertEqual(len(data["checkout"]), 1)
            self.assertEqual(sum(f["type"] == "send" for f in data["inventory"]), 1)
            self.assertNotIn("worker", data["members"])

    def test_consumer_topics(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text().replace("KafkaConsumer(", 'KafkaConsumer("other", dynamic, ')
        lines = source.splitlines()
        for body in [source, "\n".join([*lines[:2], lines[3].strip(), lines[2], *lines[4:]])]:
            worker.write_text(body)
            data = self.scan()
            self.assertEqual(
                [f["value"] for f in data["inventory"] if f["type"] == "subscribe"],
                ["other", "order.created"],
            )
            self.assertIn("worker", data["members"])
            self.assertTrue(any("unresolved subscribe" in gap for gap in data["gaps"]))

    def test_module_consumer_first_use(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        lines = worker.read_text().splitlines()
        module = "\n".join([*lines[:2], lines[3].strip()])
        for body, retained in [
            ("consumer.unsubscribe()\n    for message in consumer: pass", False),
            ("alias = consumer\n    alias.assign(parts)\n    consumer.poll()", False),
            ("cleanup()\n    read()", False),
            ("reset()\n    consumer.poll()", False),
            ("consumer.subscribe(['other'])\n    return next(consumer)", False),
            ("cleanup()\n    return list(consumer)", False),
            ("alias = consumer\n    alias.unsubscribe()\n    return process(alias)", False),
            ("apply(lambda: consumer.close())\n    return next(consumer)", False),
            ("consumer.poll()\n    cleanup()", True),
            ("for message in consumer: pass", True),
            ("consumer = other\n    consumer.close()\n    read()", True),
        ]:
            with self.subTest(body=body):
                worker.write_text(f"""{module}
cleanup = consumer.close
read = consumer.poll
def reset():
    consumer.unsubscribe()
def dispatch():
    {body}
""")
                data = self.scan()
                self.assertEqual("worker" in data["members"], retained)
                self.assertEqual(any("unresolved subscribe" in gap for gap in data["gaps"]), not retained)
                self.assertEqual(len(data["checkout"]), 2 if retained else 1)

    def test_read_only_guards_preserve_checkout(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source, loop = worker.read_text().split("    for message")
        worker.write_text(source + "    if consumer is not None:\n        for message" +
                          loop.replace("        print", "            print"))
        client = self.client.read_text()
        for guard in ("typeof fetch !== 'function'", "fetch === undefined", "!fetch"):
            with self.subTest(guard=guard):
                self.client.write_text(client.replace("return fetch", f"if ({guard}) throw Error(); return fetch"))
                data = self.scan()
                self.assertEqual([edge["status"] for edge in data["checkout"]], ["supported"] * 2)
                self.assertEqual(data["members"], ["orders", "web", "worker"])
                self.assertFalse(data["gaps"])

    def test_consumer_read_results_preserve_subscription(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for read in (
            "print(consumer.subscription())",
            "records = consumer.poll()\n    process(records)",
            "apply(consumer.poll)",
            "apply(consumer.subscription)",
            "consumer.poll()\n    apply(consumer.close)",
            "consumer.poll()\n    apply(lambda: consumer.close())",
            "cleanup = consumer.close\n    cleanup = None",
            "cleanup = consumer.close if stopping else consumer.unsubscribe",
            "def reset(): consumer.unsubscribe()\n    action = reset if enabled else noop",
            "def reset(): consumer.unsubscribe()\n    def wrapper(): reset()",
            "def reset(): consumer.close()\n    consumer.poll()\n    apply(lambda: reset())",
            "action = (lambda: consumer.close()) if enabled else noop\n    consumer.poll()\n    action()",
            "cleanup = consumer.close if stopping else consumer.unsubscribe\n    consumer.poll()\n    cleanup()",
            "read = consumer.poll\n    read()\n    read = None\n    consumer.close()",
            "action = consumer.close\n    action = consumer.poll\n    action()\n    consumer.close()",
            "self.state = [consumer.assignment()]",
            "if ready: return consumer.poll() if enabled else None",
        ):
            with self.subTest(read=read):
                worker.write_text(source.replace("    for message", f"    {read}\n    for message"))
                data = self.scan()
                self.assertEqual([link["status"] for link in data["checkout"]], ["supported"] * 2)
                self.assertIn("worker", data["members"])

    def test_late_consumer_capture(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        original = worker.read_text()
        for action in ("subscribe(topics)", "unsubscribe()", "assign(parts)", "close()", "subscription()"):
            for invocation in ("", "reset()", "prepare = reset; prepare()"):
                with self.subTest(action=action, invocation=invocation):
                    source = original.replace("    consumer =", f"    def reset():\n        consumer.{action}\n    consumer =")
                    if invocation:
                        source = source.replace("    for message", f"    {invocation}\n    for message")
                    worker.write_text(source)
                    data = self.scan()
                    retained = not invocation or action == "subscription()"
                    self.assertEqual("worker" in data["members"], retained)
                    self.assertEqual(any(f["type"] == "subscribe" for f in data["inventory"]), retained)
                    self.assertEqual(len(data["checkout"]), 2 if retained else 1)

    def test_class_method_consumer_capture(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for invocation in ("", "Settings.reset()", "prepare = Settings.reset; prepare()",
                           "Settings.configure()", "prepare = Settings.configure; prepare()",
                           "Settings().stop()", "settings = Settings(); settings.stop()",
                           "prepare = Settings().stop; prepare()"):
            with self.subTest(invocation=invocation):
                worker.write_text(source.replace("    for message", f"""    class Settings:
        @classmethod
        def reset(cls):
            consumer.unsubscribe()
        @classmethod
        def configure(cls):
            cls.reset()
        def stop(self):
            consumer.close()
    {invocation}
    for message"""))
                data = self.scan()
                self.assertEqual("worker" in data["members"], not invocation)
                self.assertEqual(len(data["checkout"]), 1 if invocation else 2)

    def test_guard_before_consumer_construction(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text().split("    for message")[0]
        for read in ("consumer.poll()", "for message in consumer: pass", "read_batch()"):
            with self.subTest(read=read):
                worker.write_text(source.replace("    consumer =", "    if not enabled: return\n    consumer =") + f"""    def read_batch():
        return consumer.poll()
    try:
        {read}
    finally:
        consumer.close()
""")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported"] * 2)
                self.assertIn("worker", data["members"])

    def test_deferred_consumer_methods(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text().split("    for message")[0]
        for capture, call in [
            ("consumer.close", "cleanup()"), ("consumer.unsubscribe", "cleanup()"),
            ("consumer.subscribe", "cleanup(topics)"), ("consumer.assign", "cleanup(parts)"),
            ("lambda: consumer.close()", "cleanup()"),
        ]:
            for before, after in [("", ""), (call, ""), ("", call)]:
                with self.subTest(capture=capture, before=before, after=after):
                    worker.write_text(source + f"""    cleanup = {capture}
    {before}
    consumer.poll()
    {after}
""")
                    data = self.scan()
                    self.assertEqual("worker" in data["members"], not before)
                    self.assertEqual(len(data["checkout"]), 1 if before else 2)

    def test_deferred_reads_do_not_precede_cancellation(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text().split("    for message")[0]
        for helper, action in [
            ("def records():\n        for record in consumer: yield record", "list(stream)"),
            ("def records():\n        consumer.poll()\n        yield from items", "next(stream)"),
            ("async def records(): return consumer.poll()", "run(stream)"),
            ("async def records(): yield consumer.poll()", "consume(stream)"),
        ]:
            with self.subTest(helper=helper):
                worker.write_text(source + f"""    {helper}
    stream = records()
    consumer.unsubscribe()
    {action}
""")
                data = self.scan()
                self.assertEqual([e["status"] for e in data["checkout"]], ["supported"])
                self.assertNotIn("worker", data["members"])
                self.assertTrue(any("unresolved subscribe" in gap for gap in data["gaps"]))

    def test_consumer_cleanup_preserves_subscription(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text().split("    for message")[0]
        for read in (
            "for message in consumer:\n            print(message)",
            "records = consumer.poll()",
            "process(consumer.poll())",
            "process(records=decode(consumer.poll()))",
            "process(*consumer.poll())",
            "finish(consumer.poll())",
            "while True:\n            records = consumer.poll()",
            "while True:\n            for message in consumer:\n                print(message)",
            "while True:\n            read_batch()",
            "while True:\n            consumer.poll()\n            if stopping: break",
        ):
            for cleanup in ("consumer.close()", "consumer.unsubscribe()", "finish()"):
                with self.subTest(read=read, cleanup=cleanup):
                    worker.write_text(source + f"""    def finish(records=None):
        consumer.unsubscribe()
    def read_batch():
        return consumer.poll()
    try:
        {read}
    finally:
        {cleanup}
""")
                    data = self.scan()
                    self.assertEqual([link["status"] for link in data["checkout"]], ["supported"] * 2)
                    self.assertIn("worker", data["members"])

    def test_consumer_alias_reassignment(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for action in ("unsubscribe()", "assign(parts)", "subscribe(topics)"):
            for condition in ("", "if switch: "):
                with self.subTest(action=action, condition=condition):
                    worker.write_text(source.replace("    for message", f"""    other = KafkaConsumer("other")
    alias = consumer
    {condition}alias = other
    alias.{action}
    for message"""))
                    data = self.scan()
                    topics = [f["value"] for f in data["inventory"] if f["type"] == "subscribe"]
                    self.assertEqual(topics, [] if condition else ["order.created"])
                    self.assertEqual("worker" in data["members"], not condition)

    def test_consumer_mutation_receivers(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for action in ("unsubscribe()", "assign(parts)", "subscribe(topics)"):
            for receiver, remaining in [
                ("(consumer if enabled else other)", []),
                ("select_client(consumer)", ["other"]),
                ("select_client(other)", ["order.created"]),
            ]:
                with self.subTest(action=action, receiver=receiver):
                    worker.write_text(source.replace("    for message", f"""    other = KafkaConsumer("other")
    {receiver}.{action}
    for message"""))
                    data = self.scan()
                    topics = [f["value"] for f in data["inventory"] if f["type"] == "subscribe"]
                    self.assertEqual(topics, remaining)
                    self.assertEqual("worker" in data["members"], "order.created" in remaining)

    def test_uncertain_consumer_alias(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for action in ("unsubscribe()", "assign(parts)", "subscribe(topics)"):
            for assignment in (
                "alias = alias if enabled else other",
                "alias: Client = other if enabled else consumer",
                "alias = select_client(other)",
            ):
                with self.subTest(action=action, assignment=assignment):
                    worker.write_text(source.replace("    for message", f"""    other = KafkaConsumer("other")
    alias = consumer
    {assignment}
    alias.{action}
    for message"""))
                    data = self.scan()
                    self.assertFalse(any(f["type"] == "subscribe" for f in data["inventory"]))
                    self.assertTrue(any("unresolved subscribe" in gap for gap in data["gaps"]))
                    self.assertEqual(data["members"], ["orders", "web"])

    def test_replaced_subscriptions(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        worker = self.root / "worker/process.py"
        source = worker.read_text()
        for action in [
            'consumer.subscribe(["other"])',
            "consumer.subscribe(topics)",
            "consumer.unsubscribe()",
            "consumer.close()",
            "alias = consumer\n    alias.close()",
            "while True:\n        if stopping: break\n        consumer.poll()\n    consumer.unsubscribe()",
            "while True:\n        if stopping: break\n        for item in consumer: pass\n    consumer.close()",
            "def read(): return consumer.poll()\n    while True:\n        if stopping: break\n        read()\n    consumer.unsubscribe()",
            "if ready: consumer.poll()\n    consumer.unsubscribe()",
            "while ready: consumer.poll()\n    consumer.unsubscribe()",
            "while True:\n        consumer.unsubscribe()\n        consumer.poll()",
            "process(consumer.poll() if ready else None)\n    consumer.unsubscribe()",
            "consumer.unsubscribe()\n    process(consumer.poll())",
            "consumer.assign(parts)",
            "alias = consumer\n    alias.unsubscribe()",
            "alias = consumer\n    alias.unsubscribe()\n    alias = None",
            "alias = consumer\n    alias.subscribe(topics)\n    alias = None",
            "alias = consumer\n    alias.assign(parts)\n    alias = None",
            "alias, = (consumer,)\n    alias.unsubscribe()",
            "for alias in [consumer]: alias.assign(parts)",
            "self.client = consumer\n    self.client.subscribe(topics)",
            "clients[0] = consumer\n    clients[0].unsubscribe()",
            "change_subscription(consumer)",
            "def apply(fn): fn()\n    apply(consumer.unsubscribe)",
            "def apply(fn): fn()\n    apply(lambda: consumer.unsubscribe())",
            "apply(fn=lambda: consumer.subscribe(topics))",
            "cleanup = lambda: consumer.close()\n    apply(cleanup)",
            "change = consumer.assign\n    apply(lambda: change(parts))",
            "def reset(): consumer.close()\n    apply(reset)",
            "def reset(): consumer.unsubscribe()\n    def wrapper(): reset()\n    apply(wrapper)",
            "def reset(): consumer.close()\n    apply(fn=lambda: reset())",
            "def reset(): consumer.assign(parts)\n    def wrapper(): reset()\n    (enabled and wrapper or noop)()",
            "def reset(): consumer.subscribe(topics)\n    action = (lambda: reset()) if enabled else noop\n    action()",
            "cleanup = consumer.close\n    cleanup()\n    cleanup = None\n    consumer.poll()",
            "cleanup: Action = consumer.unsubscribe\n    cleanup()\n    cleanup = None",
            "change = consumer.subscribe\n    change(topics)\n    change = other",
            "change = consumer.assign\n    change = change(parts)",
            "action = consumer.poll\n    action = consumer.close\n    action()",
            "cleanup = consumer.close if stopping else consumer.unsubscribe\n    cleanup()\n    consumer.poll()",
            "change: Action = consumer.assign if enabled else consumer.subscribe\n    change(parts)",
            "stop = consumer.close\n    cleanup = noop if enabled else stop\n    cleanup()",
            "(consumer.unsubscribe if enabled else consumer.close)()",
            "cleanup = enabled and consumer.close or consumer.unsubscribe\n    cleanup()",
            "def reset(): consumer.unsubscribe()\n    action = reset if enabled else noop\n    action()",
            "def reset(): consumer.assign(parts)\n    (enabled and reset or noop)()",
            "action: Action = enabled and (lambda: consumer.close()) or noop\n    action()",
            "(noop if enabled else (lambda: consumer.subscribe(topics)))()",
            "cleanup = consumer.close\n    apply(fn=cleanup)",
            "apply(consumer.assign)",
            "apply([consumer.subscribe])",
            "self.cleanup = consumer.close",
            "return consumer.unsubscribe",
            'other = KafkaConsumer("other")\n    change_subscription(consumer if enabled else other)',
            "change_subscription(client=None if enabled else consumer)",
            "self.client = consumer if enabled else None",
            "return consumer if enabled else None",
        ]:
            with self.subTest(action=action):
                worker.write_text(source.replace("    for message", f"    {action}\n    for message"))
                data = self.scan()
                self.assertFalse(any(f["type"] == "subscribe" for f in data["inventory"]))
                self.assertTrue(any("unresolved subscribe" in gap for gap in data["gaps"]))
                self.assertEqual([link["status"] for link in data["checkout"]], ["supported"])
                self.assertNotIn("worker", data["members"])
        worker.write_text(
            source.replace(
                "    for message",
                '    other = KafkaConsumer("another")\n    other.unsubscribe()\n    for message',
            )
        )
        data = self.scan()
        self.assertEqual(
            [f["value"] for f in data["inventory"] if f["type"] == "subscribe"], ["order.created"]
        )
        self.assertIn("worker", data["members"])

    def test_blocks_and_health(self):
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        api.write_text(api.read_text().replace("/health", "/health/"))
        self.client.write_text("""export async function checkout(order: string) {
  if (!order) {
    throw new Error("}");
  }
  await fetch("http://orders:8000/health/");
  return fetch(
    "http://orders:8000/api/orders",
    {method: "POST", body: order},
  );
}
fetch("http://orders:8000/api/orders", {method: "POST"});
""")
        data = self.scan()
        self.assertEqual(
            [link["source"]["value"] for link in data["checkout"]], ["/api/orders", "order.created"]
        )
        self.assertEqual(data["checkout"][0]["source"]["line"], 6)
        self.assertEqual(sum(f["value"] == "/health/" for f in data["inventory"]), 2)

    def test_hidden_untracked(self):
        git(self.root / "web", "config", "status.showUntrackedFiles", "no")
        shutil.copy(self.client, self.root / "web/extra.ts")
        data = self.scan()
        self.assertTrue(next(r["dirty"] for r in data["repositories"] if r["path"] == "web"))
        self.assertTrue(next(f["dirty"] for f in data["inventory"] if f["path"] == "extra.ts"))

    def test_external_build_breaks_local_copy_ties(self):
        self.configure_kafka()
        for name in ("web", "orders", "worker"):
            repo = self.root / name
            if name != "orders":
                (repo / "compose.yaml").write_text(f"services:\n  {name}: {{build: .}}\n")
                git(repo, "add", "compose.yaml")
                git(repo, "commit", "-qm", "Local service")
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        self.compose.write_text("services:\n  orders: {build: ./orders}\n")
        data = self.scan()
        self.assertTrue(any(f["repo"] == "orders" for f in data["inventory"]))
        self.assertFalse(any(f["repo"] == "aaa-orders" for f in data["inventory"]))
        (self.root / "docker-compose.yml").write_text("services:\n  web: {build: ./web}\n")
        (self.root / "compose.yml").write_text("services:\n  worker: {build: ./worker}\n")
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual([e["status"] for e in data["checkout"]], ["candidate"] * 2)
        self.assertFalse(data["gaps"])

    def test_inactive_external_build_cannot_displace_local_sources(self):
        self.configure_kafka()
        for name, source, setting in [
            ("web", "client.ts", "profiles: [debug]"),
            ("worker", "process.py", "scale: 0"),
            ("orders", "api.py", "deploy: {replicas: 0}"),
        ]:
            with self.subTest(name=name):
                repo = self.root / name
                if name != "orders":
                    (repo / "compose.yaml").write_text(f"services:\n  {name}: {{build: .}}\n")
                    git(repo, "add", "compose.yaml")
                    git(repo, "commit", "-qm", "Local service")
                git(repo, "remote", "add", "origin", f"https://example.org/{name}")
                copy = self.root / f"aaa-{name}"
                shutil.copytree(repo, copy)
                self.compose.write_text(f"services:\n  debug:\n    build: ./aaa-{name}\n    {setting}\n")
                data = self.scan()
                self.assertFalse(any(f["repo"] == copy.name for f in data["inventory"]))
                if name == "orders":
                    self.assert_endpoints(data)
                else:
                    self.assertTrue(any("Ambiguous configured copies" in gap for gap in data["gaps"]))
                (copy / source).unlink()
                data = self.scan()
                self.assertTrue(data["conflicts"])
                self.assert_endpoints(data)
                self.assertEqual([e["status"] for e in data["checkout"]], ["candidate"] * 2)
                shutil.rmtree(copy)

    def test_separate_client_and_subscriber_builds(self):
        self.configure_kafka()
        for name in ("web", "worker"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        self.compose.write_text("services:\n  web:\n    build: ./web\n")
        (self.root / "docker-compose.yml").write_text("services:\n  worker:\n    build: ./worker\n")
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual(data["members"], ["web"])
        self.assertEqual([link["status"] for link in data["checkout"]], ["candidate"] * 2)
        self.assertFalse(data["gaps"])

    def test_http_ownership_precedes_kafka(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        original = api.read_text()
        api.write_text(original.replace(
            "def create_order():", 'def first(): pass\n' '@app.post("/api/orders")\ndef create_order():'
        ))
        data = self.scan()
        self.assertFalse(data["checkout"])
        self.assertTrue(any("ambiguous target" in gap for gap in data["gaps"]))
        api.write_text(original)
        copy = self.root / "other-orders"
        shutil.copytree(api.parent, copy)
        other = self.root / "docker-compose.yml"
        other.write_text(self.binding.split("  worker:")[0].replace("./orders", "./other-orders"))
        for same_origin in (False, True):
            with self.subTest(same_origin=same_origin):
                if same_origin:
                    for repo in (api.parent, copy):
                        git(repo, "remote", "add", "origin", "https://example.org/orders")
                data = self.scan()
                self.assertFalse(data["checkout"])
                self.assertFalse(data["members"])
                self.assertTrue(data["gaps"])

    def test_active_builds_precede_inactive_copies(self):
        self.configure_kafka()
        for name in ("worker", "web", "orders"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        partial = self.binding.split("  broker:")[0]
        self.compose.write_text(partial + "  debug:\n    profiles: [debug]\n    build: ./aaa-worker\n")
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
        self.assertEqual(data["members"], ["orders", "web"])
        standalone = self.root / "docker-compose.yaml"
        standalone.write_text("services:\n  standalone: {build: ./aaa-worker}\n")
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual([e["status"] for e in data["checkout"]], ["supported", "candidate"])
        self.assertEqual(data["members"], ["orders", "web"])
        standalone.unlink()

        self.compose.write_text(partial.replace("8000", "8001"))
        (self.root / "compose.yml").write_text("""services:
  web: {build: ./aaa-web, scale: 0}
  orders: {build: {context: ./aaa-orders}, deploy: {replicas: 0}}
  worker: {build: ./aaa-worker, profiles: [debug]}
""")
        for name in ("web", "orders"):
            standalone.write_text(f"services:\n  {name}: {{build: ./aaa-{name}}}\n")
            data = self.scan()
            self.assert_endpoints(data)
            self.assertEqual([e["status"] for e in data["checkout"]], ["candidate"] * 2)
        standalone.unlink()
        for changed in (False, True):
            if changed:
                (self.root / "aaa-worker/extra.py").write_text("pass\n")
            data = self.scan()
            self.assert_endpoints(data)
            self.assertEqual([e["status"] for e in data["checkout"]], ["candidate"] * 2)
            self.assertEqual(data["members"], ["web"])
            self.assertEqual(bool(data["conflicts"]), changed)

    def test_partial_build_copies(self):
        self.configure_kafka()
        for name in ("orders", "worker", "web"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        partial = self.binding.split("  broker:")[0]
        for config, http in [(partial, "supported"), (partial.replace("8000", "8001"), "candidate")]:
            self.compose.write_text(config)
            data = self.scan()
            self.assert_endpoints(data)
            self.assertEqual([link["status"] for link in data["checkout"]], [http, "candidate"])
            self.assertNotIn("worker", data["members"])
        shutil.rmtree(self.root / "aaa-web")
        self.compose.write_text(partial.replace("build: ./web", "image: nginx"))
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual([link["status"] for link in data["checkout"]], ["candidate"] * 2)
        (self.root / "docker-compose.yml").write_text(
            self.compose.read_text().replace("./worker", "./aaa-worker")
        )
        data = self.scan()
        self.assertEqual(len(data["checkout"]), 1)
        self.assertTrue(data["gaps"])

    def test_service_name_without_client_build(self):
        (self.root / "orders").rename(self.root / "orders-api")
        for image in (False, True):
            if image:
                self.compose.write_text(
                    self.binding.replace("./orders", "./orders-api").replace("build: ./web", "image: nginx")
                )
            data = self.scan()
            http = [edge for edge in data["links"] if edge["source"]["type"] == "fetch"]
            self.assertEqual({e["target"]["value"] for e in http}, {"/api/orders", "/health"})
            self.assertEqual({e["target"]["repo"] for e in http}, {"orders-api"})
            self.assertEqual({e["status"] for e in http}, {"candidate"})
            self.assertEqual(data["checkout"][0]["target"]["repo"], "orders-api")
            self.assertEqual(data["members"], ["web"])

    def test_unrelated_service_does_not_hide_hostname(self):
        (self.root / "orders/compose.yaml").unlink()
        self.compose.write_text("services:\n  orders: {build: ./unrelated}\n")
        for client in [False, True]:
            if client:
                self.compose.write_text(self.compose.read_text() + "  web: {build: ./web}\n")
            data = self.scan()
            self.assertEqual(data["checkout"][0]["target"]["repo"], "orders")
            self.assertEqual(data["checkout"][0]["status"], "candidate")
            self.assertEqual(data["members"], ["web"])

    def test_hostname_candidate_survives_copy(self):
        self.configure_kafka()
        orders = self.root / "orders"
        (orders / "compose.yaml").unlink()
        git(orders, "commit", "-qam", "Use the image deployment")
        git(orders, "remote", "add", "origin", "https://example.org/orders")
        shutil.copytree(orders, self.root / "aaa-orders")
        for image in (False, True):
            if image:
                self.compose.write_text(self.binding.replace("build: ./orders", "image: orders"))
            data = self.scan()
            self.assert_endpoints(data)
            self.assertEqual(data["members"], ["web"])
            self.assertEqual([edge["status"] for edge in data["checkout"]], ["candidate"] * 2)

    def test_image_route_preserves_client_builds(self):
        self.configure_kafka()
        for name in ("web", "worker"):
            repo = self.root / name
            git(repo, "remote", "add", "origin", f"https://example.org/{name}")
            shutil.copytree(repo, self.root / f"aaa-{name}")
        self.compose.write_text(self.binding.replace("build: ./orders", "image: orders"))
        data = self.scan()
        self.assert_endpoints(data)
        self.assertEqual(data["members"], ["web"])
        self.assertEqual([link["status"] for link in data["checkout"]], ["candidate"] * 2)

    def test_ambiguous_workers_preserve_http(self):
        self.configure_kafka()
        repo = self.root / "worker"
        git(repo, "remote", "add", "origin", "https://example.org/worker")
        shutil.copytree(repo, self.root / "aaa-worker")
        self.compose.write_text(self.binding)
        (self.root / "docker-compose.yml").write_text(self.binding.replace("./worker", "./aaa-worker"))
        data = self.scan()
        self.assertEqual(data["members"], ["orders", "web"])
        self.assertEqual([link["status"] for link in data["checkout"]], ["supported"])
        self.assertTrue(any("Ambiguous configured copies" in gap for gap in data["gaps"]))

        watched = product_view.refresh(self.root.resolve())
        self.assertEqual(watched["status"], "partial")
        self.assertIsNone(watched["last_success"])

    def test_health_only_copy(self):
        git(self.root / "web", "remote", "add", "origin", "https://example.org/web")
        shutil.copytree(self.root / "web", self.root / "aaa-web")
        self.compose.write_text(self.binding)
        (self.root / "docker-compose.yml").write_text(
            self.binding.replace("./web", "./aaa-web").replace("./orders", "./unrelated")
        )
        data = self.scan()
        self.assertEqual(data["members"], ["orders", "web"])
        self.assertEqual([link["status"] for link in data["checkout"]], ["supported", "candidate"])
        self.assertEqual(data["checkout"][0]["source"]["repo"], "web")

    def test_shadowed_clients(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        source = api.read_text()
        for statement in [
            "producer = KafkaProducer()",
            "producer = KafkaProducer(bootstrap_servers=other)",
        ]:
            api.write_text(source.replace("    producer.send", f"    {statement}\n    producer.send"))
            data = self.scan()
            self.assertEqual(data["checkout"][1]["status"], "candidate")
            self.assertNotIn("worker", data["members"])
        assignment = next(line for line in source.splitlines() if line.startswith("producer ="))
        late = source.replace(assignment, "") + "\n" + assignment + "\n"
        for changed in [
            late,
            late.replace("create_order()", "create_order(producer)"),
            late.replace("    producer.send", "    producer = get_producer()\n    producer.send"),
            source.replace("    producer.send", "    client = producer\n    client.send"),
            source.replace("    producer.send", "    client: Client = producer\n    client.send"),
            source.replace("    producer.send", "    app.state.producer = producer\n    app.state.producer.send"),
            source.replace("create_order()", "create_order(producer)"),
            source.replace("    producer.send", "    producer = get_producer()\n    producer.send"),
            source.replace("    producer.send", "    producer: Client = get_producer()\n    producer.send"),
            source.replace("@app.post", "producer = other\n" "@app.post"),
            source.replace(
                "producer = KafkaProducer", "KafkaProducer = other\nproducer = KafkaProducer"
            ),
            source.replace("create_order():", "create_order(KafkaProducer):\n    producer = KafkaProducer()"),
            source.replace("from kafka import KafkaProducer", "from kafka import KafkaProducer as Factory")
            .replace("producer = KafkaProducer", "Factory = other\nproducer = Factory"),
        ]:
            api.write_text(changed)
            data = self.scan()
            self.assertNotIn("worker", data["members"])
            self.assertTrue(any("unresolved send" in gap for gap in data["gaps"]))
        api.write_text(source.replace("@app.post", "app = other\n" "@app.post"))
        data = self.scan()
        self.assertNotIn("worker", data["members"])
        self.assertTrue(any("unresolved route" in gap for gap in data["gaps"]))
        api.write_text(source)
        worker = self.root / "worker/process.py"
        original = worker.read_text()
        for name in ("KafkaConsumer", "os"):
            worker.write_text(original.replace("dispatch()", f"dispatch({name})"))
            data = self.scan()
            self.assertNotIn("worker", data["members"])
            self.assertFalse(any(link["status"] == "supported" for link in data["checkout"][1:]))

    def test_class_decorators_and_method_bindings(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        bound = 'KafkaProducer(bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"])'
        for outer, inner, status in [
            (bound, "KafkaProducer()", "supported"),
            ("KafkaProducer()", bound, "candidate"),
        ]:
            api.write_text(f"""import os
from fastapi import FastAPI
from kafka import KafkaProducer
producer = {outer}
class Orders:
    app = FastAPI()
    producer = {inner}
    @app.post("/api/orders")
    def create_order(self):
        producer.send("order.created", b"42")
""")
            data = self.scan()
            self.assertEqual([e["status"] for e in data["checkout"]], ["supported", status])
            self.assertEqual("worker" in data["members"], status == "supported")

    def test_class_names_do_not_shadow_method_imports(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        (self.root / "worker/process.py").write_text("""import os
from kafka import KafkaConsumer
class Worker:
    os = other
    KafkaConsumer = stub
    def dispatch(self):
        KafkaConsumer("order.created", bootstrap_servers=os.environ["KAFKA_BOOTSTRAP_SERVERS"])
""")
        self.assertIn("worker", self.scan()["members"])

    def test_fetch_aliases(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for template in [
            "import {ALIAS} from './stub'; function checkout() { return CALL; }",
            "import client, {ALIAS} from './stub'; function checkout() { return CALL; }",
            "function checkout({ALIAS}) { return CALL; }",
            "const checkout = ({ALIAS}) => CALL;",
            "function checkout() { const {ALIAS} = stub; return CALL; }",
            "function checkout() { ({ALIAS} = stub); return CALL; }",
        ]:
            separator = " as " if template.startswith("import") else ": "
            for local in ("fetch", "mockFetch"):
                with self.subTest(template=template, local=local):
                    original = "mockFetch" if local == "fetch" else "fetch"
                    alias = original + separator + local
                    self.client.write_text(template.replace("ALIAS", alias).replace("CALL", call))
                    data = self.scan()
                    if local == "fetch":
                        self.assertFalse(data["checkout"])
                        self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
                    else:
                        self.assertEqual(data["checkout"][0]["status"], "supported")
                        self.assertTrue(any(f["type"] == "fetch" for f in data["inventory"]))

    def test_loop_and_catch_bindings(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for header in ("for (const fetch of clients)", "for (let fetch in clients)",
                       "for (let send = stub, fetch: typeof globalThis.fetch = send; ready; step())",
                       "for (const [fetch] of clients)", "try {} catch (fetch)"):
            with self.subTest(header=header):
                self.client.write_text(f"""function checkout() {{
  {header} {{ {call}; }}
  return {call};
}}""")
                data = self.scan()
                self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
                self.assertEqual([f["line"] for f in data["inventory"] if f["type"] == "fetch"], [3])
                self.assertEqual(data["checkout"][0]["status"], "supported")

    def test_fetch_declaration_scope(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for kind in ("var", "const", "let"):
            for initializer in ("stub", "() => cached"):
                with self.subTest(kind=kind, initializer=initializer):
                    block = f"if (true) {{ {kind} fetch = {initializer}; }}"
                    self.client.write_text(f"function checkout() {{ {block} return {call}; }}")
                    data = self.scan()
                    if kind == "var":
                        self.assertFalse(data["checkout"])
                        self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
                    else:
                        self.assertEqual(data["checkout"][0]["status"], "supported")
        self.client.write_text(f"{{ var fetch = stub; }} const checkout = () => {call};")
        self.assertFalse(self.scan()["checkout"])
        self.client.write_text(f"function helper() {{ var fetch = stub; }} const checkout = () => {call};")
        self.assertEqual(self.scan()["checkout"][0]["status"], "supported")
        self.client.write_text(f"const send: typeof globalThis.fetch = stub; const checkout = () => {call};")
        self.assertEqual(self.scan()["checkout"][0]["status"], "supported")

    def test_subsequent_fetch_declarations(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for kind in ("const", "let", "var"):
            for initializer in ("stub", "make(a, b)", "() => cached"):
                with self.subTest(kind=kind, initializer=initializer):
                    self.client.write_text(f"""function checkout() {{
  if (enabled) {{
    {kind} send = {initializer}, other = stub,
      fetch: typeof globalThis.fetch = send;
    {call};
  }}
  return {call};
}}""")
                    data = self.scan()
                    self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
                    self.assertEqual([f["line"] for f in data["inventory"] if f["type"] == "fetch"],
                                     [] if kind == "var" else [7])
                    self.assertEqual(len(data["checkout"]), 0 if kind == "var" else 2)

    def test_fetch_member_access(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for expression in ("client. ", "client. /* comment */ ", "client?.\n", "client."):
            with self.subTest(expression=expression):
                self.client.write_text(f"function checkout() {{ return {expression}{call}; }}")
                self.assertFalse(self.scan()["checkout"])
        for target in ("globalThis.fetch", "window . fetch", "self['fetch']"):
            with self.subTest(target=target):
                self.client.write_text(f"{target} = stub; function checkout() {{ return {call}; }}")
                data = self.scan()
                self.assertFalse(data["checkout"])
                self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
        self.client.write_text(f"function checkout() {{ if (typeof globalThis.fetch === 'function') return {call}; }}")
        self.assertEqual(self.scan()["checkout"][0]["status"], "supported")

    def test_checkout_callback_parameters(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for source in (
            f"function checkout(done: () => void) {{ return {call}; }}",
            f"function checkout(done: (fetch: Response) => void): Response {{ return {call}; }}",
            f"const checkout = (done: () => void) => {call};",
            f"const checkout = async (done: (x: string) => void): Promise<Response> => {{ return {call}; }}",
        ):
            with self.subTest(source=source):
                self.client.write_text(source)
                data = self.scan()
                self.assertEqual(data["checkout"][0]["source"]["symbol"], "checkout")
                self.assertEqual(data["checkout"][0]["status"], "supported")

    def test_shadowed_fetch(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for source in [
            f"function checkout(fetch: LocalStub) {{ return {call}; }}",
            f"function checkout(done: () => void, fetch: LocalStub) {{ return {call}; }}",
            f"function checkout(done: (x: string) => void, fetch: LocalStub): Response {{ return {call}; }}",
            f"const checkout = (done: () => void, fetch: LocalStub) => {call};",
            f"const checkout = async (done: () => void, fetch: LocalStub) => {{ return {call}; }}",
            f"const checkout = async (fetch: LocalStub) => {{ return {call}; }}",
            f"const checkout = fetch => {call};",
            f"function checkout() {{ const fetch = stub; return {call}; }}",
            f"function checkout() {{ const send = stub, fetch: typeof globalThis.fetch = send; return {call}; }}",
            f"let send = stub, fetch: RequestFn = send; const checkout = () => {call};",
            f"function checkout() {{ const [fetch] = [stub]; return {call}; }}",
            f"function checkout() {{ const {{ transport: {{ fetch }} }} = client; return {call}; }}",
            f"function checkout() {{ ({{ transport: {{ request: fetch }} }} = client); return {call}; }}",
            f"function checkout() {{ for (fetch of clients) {{}} return {call}; }}",
            f"function checkout() {{ for ([fetch] of clients) {{}} return {call}; }}",
            f"function checkout() {{ ({{fetch}} = stub); return {call}; }}",
            f"function checkout() {{ if (true) {{ fetch = stub; }} return {call}; }}",
            f"const checkout = () => {{ if (true) {{ [fetch] = [stub]; }} return {call}; }}",
            f"function checkout() {{ if (true) {{ var [fetch] = [stub]; }} return {call}; }}",
            f"function checkout() {{ return {call}; const fetch = stub; }}",
            f"import {{fetch}} from 'stub'; function checkout() {{ return {call}; }}",
        ]:
            with self.subTest(source=source):
                self.client.write_text(source)
                data = self.scan()
                self.assertFalse(data["checkout"])
                self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
        self.client.write_text(f"""function checkout() {{
  function helper(fetch: LocalStub) {{ return {call}; }}
  return {call};
}}
""")
        data = self.scan()
        self.assertEqual(data["checkout"][0]["source"]["line"], 3)
        self.assertEqual(data["checkout"][0]["status"], "supported")

    def test_indirect_kafka_sends_are_unresolved(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        api = self.root / "orders/api.py"
        source = api.read_text().replace("producer =", "app.state.producer =")
        module = source.replace("from kafka import KafkaProducer", "import kafka").replace(
            "KafkaProducer(", "kafka.KafkaProducer("
        )
        for program, arguments in [
            (source, 'topic="order.created", value=b"42"'),
            (module, '"order.created", b"42"'),
            (module, 'topic(), b"42"'),
            (source, ""),
        ]:
            with self.subTest(arguments=arguments):
                api.write_text(program.replace(
                    'producer.send("order.created", b"42")', f"app.state.producer.send({arguments})"
                ))
                data = self.scan()
                self.assertIn("orders/api.py:8 unresolved send", data["gaps"])
                self.assertEqual(data["members"], ["orders", "web"])
                self.assertFalse(any(f["type"] == "send" for f in data["inventory"]))

    def test_only_kafka_sends(self):
        api = self.root / "orders/api.py"
        api.write_text(api.read_text() + "\nsocket.send(payload)\nresponse.send(data)\n")
        data = self.scan()
        self.assertFalse(data["gaps"])
        self.assertEqual(sum(f["type"] == "send" for f in data["inventory"]), 1)
        api.write_text(api.read_text().replace('"order.created"', "topic"))
        data = self.scan()
        self.assertEqual(len(data["gaps"]), 1)
        self.assertIn("unresolved send", data["gaps"][0])

    def test_nested_method_ownership(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for definition in (
            f"return {{ submit() {{ return {call}; }} }};",
            f"class Form {{ async submit(): Promise<Response> {{ return {call}; }} }}",
        ):
            with self.subTest(definition=definition):
                self.client.write_text(f"function checkout() {{ {definition} }}")
                data = self.scan()
                self.assertFalse(data["checkout"])
                self.assertFalse(data["members"])
                self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))
        self.client.write_text(f"""function checkout() {{
  const form = {{ submit() {{ return {call}; }} }};
  if (ready()) {{ return {call}; }}
}}""")
        data = self.scan()
        self.assertEqual([e["source"]["line"] for e in data["checkout"] if e["source"]["type"] == "fetch"], [3])

    def test_typed_arrow_boundary(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST"})'
        for signature in ("async (): Promise<Response>", "(): Response"):
            for body in (call, f"{{ return {call}; }}"):
                with self.subTest(signature=signature, body=body):
                    helper = f"const helper = {signature} => {body};"
                    self.client.write_text(f"function checkout() {{ {helper} }}")
                    data = self.scan()
                    self.assertFalse(data["checkout"])
                    self.assertFalse(data["members"])
                    self.assertEqual([f["symbol"] for f in data["inventory"] if f["type"] == "fetch"], ["helper"])
                    self.client.write_text(f"function checkout() {{ {helper}\nreturn {call}; }}")
                    self.assertEqual(self.scan()["checkout"][0]["source"]["line"], 2)

    def test_typed_checkout_arrow(self):
        self.compose.write_text(self.binding)
        call = 'fetch("http://orders:8000/api/orders", {method: "POST", body: order})'
        for body in (call, f"{{ return {call}; }}"):
            for parameter in ("order: string", "fetch: Client"):
                with self.subTest(body=body, parameter=parameter):
                    self.client.write_text(f"export const checkout = async ({parameter}): Promise<Response> => {body};")
                    data = self.scan()
                    if parameter == "order: string":
                        self.assertEqual(data["checkout"][0]["status"], "supported")
                        self.assertEqual(data["checkout"][0]["source"]["symbol"], "checkout")
                    else:
                        self.assertFalse(data["checkout"])
                        self.assertTrue(any("unresolved fetch" in gap for gap in data["gaps"]))

    def test_arrow_ownership(self):
        call = 'fetch("http://orders:8000/api/orders", {method: "POST", body: order})'
        for body in [call, f"{{ return {call}; }}"]:
            self.client.write_text(f"export const checkout = async (order: string) => {body};")
            data = self.scan()
            self.assertEqual(len(data["checkout"]), 2)
            self.assertEqual(data["checkout"][0]["source"]["symbol"], "checkout")
        self.client.write_text(f"""function checkout(order: string) {{
  const helper = () => {call};
  items.map(item => {call});
  return {call};
}}
""")
        data = self.scan()
        self.assertEqual([link["source"]["line"] for link in data["checkout"]], [4, 7])
        self.assertEqual(
            [f["symbol"] for f in data["inventory"] if f["type"] == "fetch"],
            ["helper", "", "checkout"],
        )

    def test_bound_copies(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        control = self.scan()
        self.assertEqual([link["status"] for link in control["checkout"]], ["supported", "supported"])
        for name in ("web", "orders", "worker"):
            with self.subTest(name=name):
                repo = self.root / name
                git(repo, "remote", "add", "origin", f"https://github.com/fork/{name}")
                shutil.copytree(repo, self.root / f"another-copy-{name}")
                data = self.scan()
                self.assert_endpoints(data)
                self.assertEqual(data["members"], control["members"])
                self.assertEqual(data["checkout"], control["checkout"])
                self.assertEqual(data["links"], control["links"])

        command = [sys.executable, cli, self.root]
        before = [subprocess.check_output(command + args) for args in ([], ["--json"])]
        for name in ("worker/process.py", "orders/api.py", "web/client.ts"):
            with self.subTest(deleted=name):
                path = self.root / name
                original = path.read_bytes()
                path.unlink()
                data = self.scan()
                self.assertTrue(data["conflicts"])
                self.assertFalse(any(f["repo"].startswith("another-copy-") for f in data["inventory"]))
                expected = ["supported"] if name == "worker/process.py" else []
                self.assertEqual([link["status"] for link in data["checkout"]], expected)
                self.assertNotIn("worker", data["members"])
                path.write_bytes(original)
                self.assertEqual(
                    [subprocess.check_output(command + args) for args in ([], ["--json"])], before
                )

    def test_deployment(self):
        self.compose.write_text(self.binding)
        self.assertEqual(self.scan()["checkout"][1]["status"], "candidate")
        self.configure_kafka()
        for config, expected in [
            (self.binding, ["supported", "supported"]),
            (self.binding.replace("  broker:", "  broker:\n    profiles: [debug]"), ["supported", "candidate"]),
            (self.binding.replace("build: ./web", "image: nginx"), ["candidate", "supported"]),
            (self.binding.replace("broker:9092", "other:9092", 1), ["supported", "candidate"]),
            (self.binding.replace("KAFKA_BOOTSTRAP_SERVERS", "OTHER"), ["supported", "candidate"]),
            (
                self.binding + "    networks: [isolated]\nnetworks:\n  isolated: {}\n",
                ["supported", "candidate"],
            ),
            (self.binding.split("  broker:")[0], ["supported", "candidate"]),
            (self.binding.replace('expose: ["9092"]', 'expose: ["9093"]'), ["supported", "candidate"]),
            (self.binding.replace("8000", "8001"), ["candidate", "supported"]),
        ]:
            with self.subTest(config=config):
                self.compose.write_text(config)
                data = self.scan()
                self.assertEqual([link["status"] for link in data["checkout"]], expected)
                self.assertEqual("worker" in data["members"], expected == ["supported", "supported"])
                self.assert_endpoints(data)

        self.compose.write_text(self.binding.split("  worker:")[0])
        (self.root / "docker-compose.yml").write_text(
            self.binding.replace("build: ./web", "image: nginx")
        )
        data = self.scan()
        self.assertEqual([link["status"] for link in data["checkout"]], ["supported", "candidate"])
        self.assertNotIn("worker", data["members"])

    def test_collision_and_removal(self):
        (self.root / "unrelated/server.py").write_text(
            (self.root / "orders/api.py").read_text().split("def create_order")[0]
            + "def wrong(): pass\n"
        )
        self.assertEqual(self.scan()["checkout"][0]["target"]["repo"], "orders")
        source = self.client.read_text()
        self.client.write_text(source.replace("POST", "PUT"))
        self.assertFalse(self.scan()["checkout"])
        self.assertTrue(self.scan()["gaps"])
        self.client.write_text(source.replace('"http://orders:8000/api/orders"', "url"))
        self.assertTrue(self.scan()["gaps"])
        self.assertFalse(self.scan()["checkout"])
        self.client.write_text(source)
        (self.root / "worker/process.py").write_text("")
        self.assertEqual(len(self.scan()["checkout"]), 1)

    def test_copies(self):
        git(self.root / "web", "worktree", "add", "-q", "--detach", self.root / "copy")
        self.assertEqual(len(self.scan()["checkout"]), 2)
        (self.root / "copy/client.ts").write_text("")
        self.assertTrue(self.scan()["conflicts"])
        git(self.root / "orders", "remote", "add", "origin", "git@github.com:fork/project.git")
        git(self.root / "worker", "remote", "add", "origin", "https://github.com/fork/project")
        self.assertEqual(len(self.scan()["conflicts"]), 2)

    def test_scope(self):
        (self.root / "web/.gitignore").write_text("ignored/\n")
        (self.root / "web/ignored").mkdir()
        git(self.root / "web/ignored", "init", "-q")
        (self.root / "web/tokens").mkdir()
        (self.root / "web/token").mkdir()
        for path in [
            "tokens/production.ts", "bearerToken.ts", "bearer-tokens.ts",
            "ignored/x.ts", "secrets.ts", ".env.ts", "api-key.ts", "API_TOKEN.ts",
            "private-key.ts", "private.key.ts", "authTokens.ts", "refresh_tokens.ts",
            "refreshToken.ts", "refresh-token.ts",
        ]:
            shutil.copy(self.client, self.root / "web" / path)
        for path in [
            "api_token.py", "privateKey.py", "tokens.py", "accessToken.py", "refreshTokens.py",
            "token/production.py", "bearer_token.py", "bearerTokens.py",
        ]:
            shutil.copy(self.root / "orders/api.py", self.root / "web" / path)
        (self.root / "web/link.ts").symlink_to(self.client)
        data = self.scan()
        self.assertFalse(data["gaps"])
        self.assertEqual(len(data["repositories"]), 4)
        self.assertEqual(len(data["links"]), 3)
        self.assertEqual({f["path"] for f in data["inventory"]}, {"api.py", "client.ts", "process.py", "server.py"})

    def test_external_git_files(self):
        for name, setting in [("orders", "core.attributesFile"), ("web", "core.excludesFile")]:
            git(self.root / name, "config", setting, str(self.root.parent / "outside"))
        data = self.scan()
        self.assertEqual({r["path"] for r in data["repositories"]}, {"worker", "unrelated"})
        self.assertEqual(sum("unavailable repository" in gap for gap in data["gaps"]), 2)
        self.assertFalse(data["checkout"])

    def test_untrusted_code(self):
        flag = self.root / "executed"
        (self.root / "web/evil.py").write_text(f'open({str(flag)!r},"w")')
        (self.root / "web/evil.ts").write_text(f'Bun.write({str(flag)!r}, "bad")')
        git(self.root / "orders", "config", "core.fsmonitor", f"touch {flag}")
        git(self.root / "worker", "config", "filter.bad.clean", f"touch {flag}")
        (self.root / "worker/.gitattributes").write_text("*.py filter=bad")
        data = self.scan()
        self.assertFalse(flag.exists())
        self.assertTrue(data["gaps"])
        self.assertTrue(next(repo for repo in data["repositories"] if repo["path"] == "orders"))

    def test_reconcile_without_events(self):
        self.configure_kafka()
        self.compose.write_text(self.binding)
        file = self.root / "worker/process.py"
        original = file.read_text()
        stamp = file.stat()
        first = product_view.refresh(self.root.resolve())
        current = first
        for topic in ("order.deleted", "order.updated", "order.created"):
            file.write_text(original.replace("order.created", topic))
            os.utime(file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            current = product_view.refresh(self.root.resolve(), current)
            self.assertIn("worker", " ".join(current["changes"]))
            self.assertEqual(len(current["checkout"]), 2 if topic == "order.created" else 1)
        self.assertEqual(current["checkout"], first["checkout"])
        file.unlink()
        current = product_view.refresh(self.root.resolve(), current)
        self.assertEqual(len(current["checkout"]), 1)
        self.assertNotIn("worker", current["members"])

    def test_watch_files_without_facts(self):
        root = self.root.resolve()
        (root / "web/notes.txt").write_text("keep dirty")
        current = product_view.refresh(root)
        for name in ("web/helper.py", "web/helper.ts", "compose.yaml"):
            with self.subTest(name=name):
                file = root / name
                original = self.binding if file == root / "compose.yaml" else "x = 1"
                for content in (original, original + "\n", None, original):
                    if content is None:
                        file.unlink()
                    else:
                        file.write_text(content)
                    current = product_view.refresh(root, current)
                    self.assertIn(name, " ".join(current["changes"]))
                self.assertFalse(product_view.refresh(root, current)["changes"])
        self.assertNotIn("fingerprints", self.scan())

    def test_watch_syntax_error_and_recovery(self):
        root = self.root.resolve()
        file = root / "web/helper.py"
        file.write_text("x = 1")
        first = product_view.refresh(root)
        file.write_text("x =")
        partial = product_view.refresh(root, first)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["last_success"], first["last_success"])
        self.assertIn("Coverage changed", partial["changes"])
        file.write_text("x = 1")
        current = product_view.refresh(root, partial)
        self.assertEqual(current["status"], "current")
        self.assertIn("Coverage changed", current["changes"])

    def test_watch_deployment_coverage(self):
        root = self.root.resolve()
        self.compose.write_text(self.binding)
        first = product_view.refresh(root)
        override = root / "compose.override.yaml"
        override.write_text("services: {}")
        partial = product_view.refresh(root, first)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["last_success"], first["last_success"])
        self.assertIn("Coverage changed", partial["changes"])
        self.assertIn("Coverage incomplete", "\n".join(product_view.markdown(partial)))
        override.unlink()
        for service in ("image: busybox\n    network_mode: service:orders",
                        "profiles: [debug]\n    build: ${DEBUG_DIR}"):
            with self.subTest(service=service):
                self.compose.write_text(self.binding + "  debug:\n    " + service + "\n")
                partial = product_view.refresh(root, first)
                self.assertEqual(partial["status"], "partial")
                self.assertEqual(partial["last_success"], first["last_success"])
        self.compose.write_text(self.binding)
        (root / "worker/process.py").unlink()
        current = product_view.refresh(root, partial)
        self.assertTrue(any("missing or ambiguous target" in gap for gap in current["gaps"]))
        self.assertEqual(current["status"], "current")
        self.assertGreater(current["last_success"], first["last_success"])

    def test_export_interrupts_propagate(self):
        root = str(self.root)
        product_view.save(self.root / "view.json", product_view.refresh(self.root.resolve()))
        for args, boundary in [
            ([root, "--json"], "subprocess.run"),
            ([root, "--json"], "builtins.print"),
            ([root], "builtins.print"),
            (["--show", root], "pathlib.Path.read_text"),
            (["--show", root], "builtins.print"),
        ]:
            with self.subTest(args=args, boundary=boundary), patch("sys.argv", [str(cli), *args]):
                with patch(boundary, side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    runpy.run_path(str(cli), run_name="__main__")

    def test_live_interrupts_exit_cleanly(self):
        session = str(self.root / "session")
        for args in ([str(self.root / "web"), "--watch", session], ["--follow", session]):
            with self.subTest(args=args), patch("sys.argv", [str(cli), *args]):
                with patch("time.sleep", side_effect=KeyboardInterrupt), patch("builtins.print"):
                    with self.assertRaises(SystemExit) as stopped:
                        runpy.run_path(str(cli), run_name="__main__")
                    self.assertEqual(stopped.exception.code, 0)

    def test_watch_incomplete_nested_repository(self):
        root = self.root.resolve()
        first = product_view.refresh(root)
        child = root / "web/child"
        shutil.copytree(root / "worker", child)
        objects = child / ".git/objects"
        objects.rename(child / ".git/pending-objects")
        partial = product_view.refresh(root, first)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["last_success"], first["last_success"])
        self.assertIn("web/child: unavailable repository", partial["gaps"])
        self.assertEqual({repo["path"] for repo in partial["repositories"]},
                         {"web", "orders", "worker", "unrelated"})
        self.assertFalse(any(fact["path"] == "child/process.py" for fact in partial["inventory"]))
        (child / ".git/pending-objects").rename(objects)
        restored = product_view.refresh(root, partial)
        self.assertEqual(restored["status"], "current")
        self.assertIn("Discovered web/child", restored["changes"])

    def test_watch_missing_head(self):
        root = self.root.resolve()
        head = root / "worker/.git/HEAD"
        original = head.read_bytes()
        first = product_view.refresh(root)
        head.unlink()
        for previous in (None, first):
            with self.subTest(initial=previous is None):
                partial = product_view.refresh(root, previous)
                self.assertEqual(partial["status"], "partial")
                self.assertEqual(partial["last_success"], previous and previous["last_success"])
                self.assertIn("worker: unavailable repository", partial["gaps"])
                self.assertEqual(len(partial["checkout"]), 1)
        target = root / "saved-head"
        target.write_bytes(original)
        head.symlink_to(target)
        partial = product_view.refresh(root, first)
        self.assertEqual(partial["status"], "partial")
        self.assertIn("worker: unavailable repository", partial["gaps"])
        head.unlink()
        head.write_bytes(original)
        restored = product_view.refresh(root, partial)
        self.assertEqual(restored["status"], "current")
        self.assertEqual(len(restored["checkout"]), 2)

    def test_watch_recovery(self):
        root = self.root.resolve()
        workspace = root / "workspace"
        workspace.mkdir()
        for name in ("web", "orders", "worker", "unrelated"):
            (root / name).rename(workspace / name)
        views = product_view.watch(workspace)
        first = next(views)
        offline = workspace.rename(root / "offline")
        for _ in range(2):
            failed = next(views)
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["last_success"], first["last_success"])
            self.assertFalse(failed["changes"])
            self.assertFalse(failed["checkout"])
        shutil.copytree(offline / "web", offline / "mobile")
        (offline / "worker/process.py").unlink()
        offline.rename(workspace)
        restored = next(views)
        self.assertEqual(restored["status"], "current")
        self.assertIn("Discovered mobile", restored["changes"])
        self.assertIn("worker/process.py", " ".join(restored["changes"]))
        self.assertIn(first["as_of"], " ".join(restored["changes"]))
        self.assertIn("Discovered mobile", "\n".join(product_view.markdown(restored)))
        self.assertFalse(next(views)["changes"])

        head = workspace / "worker/.git/HEAD"
        original = head.read_bytes()
        head.unlink()
        partial = next(views)
        self.assertEqual(partial["status"], "partial")
        workspace.rename(offline)
        self.assertEqual(next(views)["status"], "failed")
        offline.rename(workspace)
        head.write_bytes(original)
        recovered = next(views)
        self.assertIn(partial["as_of"], " ".join(recovered["changes"]))
        self.assertIn("Discovered worker", recovered["changes"])

    def test_watch_failure(self):
        first = product_view.refresh(self.root.resolve())
        (self.root / "worker/.git/config").write_text("[invalid")
        partial = product_view.refresh(self.root.resolve(), first)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["last_success"], first["last_success"])
        self.assertIn("worker: unavailable repository", partial["gaps"])
        self.assertEqual(len(partial["checkout"]), 1)
        self.assertNotIn("removed", str(partial["changes"]))
        failed = product_view.refresh(self.root / "absent", partial)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["last_success"], first["last_success"])
        self.assertFalse(failed["checkout"])
        self.assertFalse(failed["changes"])

    def test_interrupted_save_and_expiry(self):
        file = self.root / "view.json"
        first = product_view.refresh(self.root.resolve())
        product_view.save(file, first)
        with patch.object(Path, "replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                product_view.save(file, {})
        self.assertEqual(json.loads(file.read_text()), first)
        first["expires"] = "2000-01-01T00:00:00+00:00"
        output = "\n".join(product_view.markdown(first))
        self.assertIn("expired", output)
        self.assertNotIn("**candidate**", output)

    def follow_once(self):
        output = StringIO()
        with patch("sys.stdout", output), patch("time.sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                product_view.follow(self.root / "view.json")
        return output.getvalue()

    def test_saved_controls(self):
        root = self.root.resolve()
        first = product_view.refresh(root)
        (root / "web/note\t1.py").write_text("x = 1")
        product_view.save(root / "view.json", product_view.refresh(root, first))
        shown = subprocess.check_output([sys.executable, cli, "--show", root], text=True)
        self.assertIn("note?1.py", shown)
        self.assertEqual(shown, self.follow_once())

    def test_saved_timestamps(self):
        current = product_view.refresh(self.root.resolve())
        cases = {"one-shot": self.scan()}
        for key in ("expires", "as_of", "last_success"):
            cases[key] = {k: v for k, v in current.items() if k != key}
            for value in (None, "bad", "2026-01-01T00:00:00", "2099-01-01T00:00:00+00:00"):
                cases[key, value] = dict(current, **{key: value})
        for case, view in cases.items():
            product_view.save(self.root / "view.json", view)
            with self.subTest(case=case, mode="follow"):
                self.assertEqual(self.follow_once().strip(), "Checkout snapshot unavailable")
            with self.subTest(case=case, mode="show"):
                result = subprocess.run([sys.executable, cli, "--show", self.root],
                                        text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_watch_missing_ripgrep(self):
        root = self.root.resolve()
        with patch.dict(os.environ, PATH=str(root)):
            failed = product_view.refresh(root)
            missing = product_view.refresh(root / "missing")
        self.assertEqual(failed["status"], "failed")
        self.assertIn("ripgrep", " ".join(failed["gaps"]))
        self.assertIn("ripgrep", "\n".join(product_view.markdown(failed)))
        self.assertIn("Workspace unavailable", "\n".join(product_view.markdown(missing)))

    def test_follow_terminal_summary(self):
        root = self.root.resolve()
        first = product_view.refresh(root)
        self.client.write_text(self.client.read_text() + "\n")
        mobile = root / "mobile"
        mobile.mkdir()
        git(mobile, "init", "-q")
        for index in range(24):
            (mobile / f"helper{index}.py").write_text("x = 1\n")
        current = product_view.refresh(root, first)
        file = root / "view.json"
        product_view.save(file, current)

        def render(terminal):
            output = StringIO()
            with patch("sys.stdout", output), patch.object(output, "isatty", return_value=terminal):
                with patch("time.sleep", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                    product_view.follow(file)
            return output.getvalue()

        live = render(True)
        rows = []
        for line in live.splitlines():
            rows.extend(line[i:i + 80] for i in range(0, max(1, len(line)), 80))
        self.assertGreater(len(rows), 24)
        visible = "".join(rows[-23:])
        self.assertEqual(live.count("Changed scan evidence: mobile/"), 24)
        self.assertIn("Discovered mobile", visible)
        for detail in ("**current** · Scope", "Repositories scanned: 5", current["as_of"],
                       current["expires"], current["last_success"], "Changed scan evidence: web/client.ts"):
            self.assertIn(detail, visible)
        self.assertIn("client.ts#L2", live)
        exported = subprocess.check_output([sys.executable, cli, "--show", root], text=True)
        self.assertEqual(render(False), exported)
        self.assertLess(exported.index("**current**"), exported.index("## Service inventory"))

    def test_markdown(self):
        output = subprocess.check_output([sys.executable, cli, self.root], text=True)
        path, inventory = output.split("## Service inventory")
        self.assertNotIn("/health", path)
        self.assertIn("/health", inventory)
        self.assertIn("api.py#L5", path)
        self.assertIn("api.py#L7", path)
        self.assertIn("client.ts#L2", path)
        self.assertIn("process.py#L3", path)
        self.assertEqual(path.count("**candidate**"), 2)


class Benchmark(unittest.TestCase):
    def test_baseline_with_piped_stdin(self):
        with tempfile.TemporaryDirectory() as workspace:
            output = subprocess.check_output(
                [sys.executable, fixtures / "benchmark.py", workspace, "--baseline"],
                input=b"unrelated input\n",
            )
            self.assertEqual(len(output.splitlines()), 11)
            self.assertIn(b"median", output)
            file = Path(workspace) / "app0/f0.py"
            file.rename(file.with_name("replacement.py"))
            result = subprocess.run(
                [sys.executable, fixtures / "benchmark.py", workspace, "--baseline"],
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"incomplete enumeration or search", result.stderr)

    def test_duplicate_displacing_route(self):
        data = {
            "repositories": [{"path": f"app{i}"} for i in range(20)],
            "inventory": [
                dict(repo=f"app{i}", path=f"f{j}.py", type="route", method="GET", value=f"/{j}")
                for i in range(20) for j in range(500)
            ],
            "gaps": [],
        }
        script = fixtures / "benchmark.py"
        with patch("sys.argv", [str(script), str(fixtures)]), patch("subprocess.check_output") as scan:
            valid = json.dumps(data)
            for field in ("inventory", "repositories"):
                with self.subTest(field=field):
                    invalid = json.loads(valid)
                    if field == "inventory":
                        invalid[field][-1] = invalid[field][0]
                    else:
                        invalid[field].append(invalid[field][0])
                    scan.reset_mock()
                    scan.side_effect = [valid, json.dumps(invalid)]
                    with self.assertRaisesRegex(RuntimeError, "incomplete scan"):
                        runpy.run_path(str(script))
                    self.assertEqual(scan.call_count, 2)
