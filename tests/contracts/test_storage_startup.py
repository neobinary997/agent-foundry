import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class StorageStartupContract(unittest.TestCase):
    def test_unavailable_backend_fails_without_fallback(self) -> None:
        for backend in ("mysql", "postgresql"):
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

    def test_sqlite_uses_the_selected_file_or_refuses_to_start(self) -> None:
        command = [sys.executable, "-m", "agent_foundry", "--storage", "sqlite"]
        with TemporaryDirectory() as root:
            database = Path(root) / "development.db"
            for _ in range(2):
                started = subprocess.run(
                    [*command, "--sqlite-path", str(database), "--require-persistent-audit"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertTrue(database.is_file())
            for args in ([], ["--sqlite-path", root]):
                with self.subTest(args=args):
                    refused = subprocess.run(
                        [*command, *args], capture_output=True, text=True, timeout=5
                    )
                    self.assertEqual(refused.returncode, 1, refused.stderr)
                    self.assertIn("sqlite", refused.stderr)
                    self.assertNotIn("Traceback", refused.stderr)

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
