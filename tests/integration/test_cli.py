import io
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from agent_foundry import __main__ as cli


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

    def test_model_bindings_are_explicit_and_reject_untrusted_values(self) -> None:
        args = ["agent_foundry", "--storage", "memory", "--web"]
        endpoint = "https://model.invalid/v1"
        valid = ["--model-binding", endpoint, "env:TEST_MODEL"]
        for extra, expected in (([], {}), (valid, {endpoint: "env:TEST_MODEL"})):
            with (
                patch.object(sys, "argv", args + extra),
                patch.object(cli, "start") as start,
                patch("uvicorn.run"),
                patch("agent_foundry.channels.http.create_app"),
                patch("os.environ", {}),
            ):
                cli.main()
                self.assertEqual(start.call_args.kwargs["provider_credentials"], expected)
        for extra in (
            valid + valid,
            ["--model-binding", endpoint, "synthetic-plaintext"],
            ["--model-binding", endpoint + "?auth=synthetic-plaintext", "env:TEST_MODEL"],
        ):
            with (
                patch.object(sys, "argv", args + extra),
                patch.object(cli, "start") as start,
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as error,
            ):
                cli.main()
            self.assertEqual(error.exception.code, 2)
            self.assertNotIn("synthetic-plaintext", errors.getvalue())
            start.assert_not_called()
