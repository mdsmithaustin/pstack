import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

fixtures = Path(__file__).resolve().parents[1] / "evals/product-view"
cli = fixtures.parents[1] / "tools/product_view.py"


def git(repo, *args):
    subprocess.run(
        ["git", "-C", repo, "-c", "user.name=Fixture", "-c", "user.email=fixture", *args],
        check=True,
    )


class ProductView(unittest.TestCase):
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
        return json.loads(subprocess.check_output(["python3", cli, self.root, "--json"]))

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
                self.assertEqual(data["members"], control["members"])
                self.assertEqual(data["checkout"], control["checkout"])
                self.assertEqual(data["links"], control["links"])

    def test_deployment(self):
        self.compose.write_text(self.binding)
        self.assertEqual(self.scan()["checkout"][1]["status"], "candidate")
        self.configure_kafka()
        for config, expected in [
            (self.binding, ["supported", "supported"]),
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
                for link in data["checkout"]:
                    for end in ("source", "target"):
                        evidence = link[end]
                        self.assertTrue(
                            evidence["digest"] and evidence["line"] and evidence["revision"]
                        )
                        self.assertFalse(evidence["dirty"])
                        self.assertTrue((self.root / evidence["repo"] / evidence["path"]).is_file())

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
        for path in ["ignored/x.ts", "secrets.ts", ".env.ts"]:
            shutil.copy(self.client, self.root / "web" / path)
        (self.root / "web/link.ts").symlink_to(self.client)
        self.assertEqual(len(self.scan()["repositories"]), 4)
        self.assertEqual(len(self.scan()["links"]), 3)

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

    def test_markdown(self):
        output = subprocess.check_output(["python3", cli, self.root], text=True)
        path, inventory = output.split("## Service inventory")
        self.assertNotIn("/health", path)
        self.assertIn("/health", inventory)
        self.assertIn("api.py#L5", path)
        self.assertIn("client.ts#L2", path)
        self.assertIn("process.py#L3", path)
        self.assertEqual(path.count("**candidate**"), 2)
