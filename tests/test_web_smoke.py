"""Exercise the native Linux guard without launching Docker or opening sockets."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform.startswith("linux"), "native Linux smoke")
class PortGuard(unittest.TestCase):
    def run_guard(self, probe):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, script in {"ss": probe, "docker": "echo docker >>calls; exit 1"}.items():
                path = root / name
                path.write_text("#!/bin/sh\n" + script + "\n")
                path.chmod(0o755)
            result = subprocess.run(
                ["bash", str(ROOT / "scripts/smoke_web_container.sh"), "test:local"],
                env={**os.environ, "PATH": folder + os.pathsep + os.environ["PATH"]},
                cwd=root, capture_output=True, text=True, timeout=5,
            )
            self.assertNotEqual(result.returncode, 0)
            return (root / "calls").exists()

    def test_probe_failure_aborts_before_docker(self):
        self.assertFalse(self.run_guard("exit 2"))

    def test_busy_port_aborts_before_docker(self):
        self.assertFalse(self.run_guard("echo LISTEN"))

    def test_free_port_reaches_docker(self):
        self.assertTrue(self.run_guard("exit 0"))


class SmokeAssertions(unittest.TestCase):
    def test_optimized_python_rejected_before_network_access(self):
        result = subprocess.run(
            [sys.executable, "-O", "-c", "from scripts import smoke_web_http"],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires assertions", result.stderr)
