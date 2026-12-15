"""Re-running demo setup must keep separate checkouts on separate volumes."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class BootstrapTests(unittest.TestCase):
    def test_project_survives_repeated_setup_without_leaking_into_backend(self):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "scripts"
            scripts.mkdir()
            for name in ("bootstrap_local.py", "keycloak_policy.py"):
                shutil.copyfile(Path(__file__).resolve().parents[1] / name, scripts / name)
            command = [sys.executable, str(scripts / "bootstrap_local.py")]
            local = Path(tmp) / ".local"
            compose = local / "compose.env"
            subprocess.run(command, check=True, capture_output=True)
            access = (local / "access.json").read_bytes()
            project = "COMPOSE_PROJECT_NAME=verein-demo"
            with compose.open("a") as stream:
                stream.write(project + "\n")
            subprocess.run(command, check=True, capture_output=True)
            self.assertEqual(compose.read_text().splitlines().count(project), 1)
            self.assertNotIn("COMPOSE_PROJECT_NAME", (local / "backend.env").read_text())
            self.assertTrue((local / "access.json").read_bytes() == access)
            compose.write_text("COMPOSE_PROJECT_NAME=invalid name\n")
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertTrue(compose.read_text().startswith("COMPOSE_PROJECT_NAME=invalid name"))
