import subprocess
import sys
import unittest


class StorageStartupContract(unittest.TestCase):
    def test_unavailable_backend_fails_without_fallback(self) -> None:
        for backend in ("sqlite", "mysql", "postgresql"):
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

    def test_memory_respects_persistent_audit_requirement(self) -> None:
        command = [sys.executable, "-m", "agent_foundry", "--storage", "memory"]
        started = subprocess.run(command, capture_output=True, text=True, timeout=5)
        self.assertEqual(started.returncode, 0, started.stderr)

        refused = subprocess.run(
            [*command, "--require-persistent-audit"], capture_output=True, text=True, timeout=5
        )
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn("memory", refused.stderr)
        self.assertIn("持久审计", refused.stderr)
        self.assertNotIn("Traceback", refused.stderr)
