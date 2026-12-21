import subprocess
import sys
import unittest


class StartupTests(unittest.TestCase):
    def test_invalid_storage_lists_all_choices(self) -> None:
        for args in ((), ("--storage",), ("--storage", "unknown")):
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, "-m", "agent_foundry", *args],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("--storage", result.stderr)
                for backend in ("memory", "sqlite", "mysql", "postgresql"):
                    self.assertIn(backend, result.stderr)
