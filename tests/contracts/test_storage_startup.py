import subprocess
import sys
import unittest


class StorageStartupContract(unittest.TestCase):
    def test_unavailable_backend_fails_without_fallback(self) -> None:
        for backend in ("memory", "sqlite", "mysql", "postgresql"):
            with self.subTest(backend=backend):
                result = subprocess.run(
                    [sys.executable, "-m", "agent_foundry", "--storage", backend],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn(backend, result.stderr)
                self.assertIn("尚未接入", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
