"""Check the startup plan using only a synthetic project and no Docker daemon."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import os

ROOT = Path(__file__).resolve().parents[1]


class Startup(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "srcs").mkdir()
        shutil.copy(ROOT / "Makefile", self.root)
        shutil.copy(ROOT / "srcs/docker-compose.yml", self.root / "srcs")
        self.env = dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"],
                        DOCKER_HOST="unix:///nonexistent-inception-test.sock",
                        DATA_PATH=str(self.root / "empty data"), DOMAIN_NAME="site.invalid",
                        MYSQL_DATABASE="example", MYSQL_USER="example", WP_TITLE="Example",
                        WP_ADMIN_USER="owner", WP_ADMIN_EMAIL="owner@example.invalid",
                        WP_USER="writer", WP_USER_EMAIL="writer@example.invalid")

    def command(self, *args, **overrides):
        return subprocess.run(args, cwd=self.root, env={**self.env, **overrides},
                              timeout=15, capture_output=True, text=True)

    def test_no_host_or_volume_deletion(self):
        for target in ("re", "fclean"):
            plan = self.command("make", "-n", target)
            self.assertEqual(plan.returncode, 0, plan.stderr)
            self.assertNotIn("rm -rf", plan.stdout)
            self.assertNotIn("down -v", plan.stdout)
            self.assertNotIn("sudo", plan.stdout)

    def test_start_waits_for_dependencies(self):
        plan = self.command("make", "-n", "up")
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.assertIn("--wait --wait-timeout", plan.stdout)
        self.assertLess(plan.stdout.index("config --quiet"), plan.stdout.index("mkdir"))

    def test_empty_and_relative_paths_rejected_before_writes(self):
        for path in ("", "/", "relative", "/tmp/.."):
            result = self.command("make", "preflight", DATA_PATH=path)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("DATA_PATH", result.stderr)
        self.assertFalse((self.root / "secrets").exists())

    def test_existing_data_disables_first_install(self):
        for directory in ("mariadb", "wordpress"):
            with self.subTest(directory=directory):
                base = self.root / ("stored " + directory)
                saved = base / directory / ".existing"
                saved.parent.mkdir(parents=True)
                saved.write_text("fixture")
                result = self.command("make", "secrets", DATA_PATH=str(base))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Keeping existing site configuration", result.stderr)
                self.assertFalse((self.root / "secrets").exists())
                self.assertEqual(saved.read_text(), "fixture")

    def test_empty_root_rejected_by_make(self):
        result = self.command("make", "preflight", DATA_PATH="")
        self.assertIn("DATA_PATH must not be empty", result.stderr)

    def test_preflight_has_no_side_effects(self):
        result = self.command("make", "preflight")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(Path(self.env["DATA_PATH"]).exists())
        self.assertFalse((self.root / "secrets").exists())

    def test_linked_data_directory_rejected(self):
        db = Path(self.env["DATA_PATH"]) / "mariadb"
        db.parent.mkdir()
        db.symlink_to(self.root, target_is_directory=True)
        result = self.command("make", "preflight")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("real directory", result.stderr)
        self.assertTrue(db.is_symlink())

    def test_compose_contract(self):
        command = ["docker", "compose", "-f", "srcs/docker-compose.yml", "config", "--format", "json"]
        result = self.command(*command)
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(result.stdout)
        services = config["services"]
        self.assertEqual(set(services), {"nginx", "wordpress", "mariadb"})
        for service in ("wordpress", "mariadb"):
            self.assertFalse(services[service].get("ports"))
            volume = config["volumes"][service + "_data"]
            self.assertEqual(volume["driver_opts"]["device"], self.env["DATA_PATH"] + "/" + service)
        port, = services["nginx"]["ports"]
        self.assertEqual((port["host_ip"], port["published"], port["target"]), ("127.0.0.1", "443", 443))
        for consumer, provider in [("nginx", "wordpress"), ("wordpress", "mariadb")]:
            self.assertEqual(services[consumer]["depends_on"][provider]["condition"], "service_healthy")
        self.assertNotEqual(self.command(*command, MYSQL_USER="").returncode, 0)
