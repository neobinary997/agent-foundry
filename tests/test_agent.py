import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from opspilot import AgentError
from opspilot.__main__ import main
from opspilot.codex import CodexAgent


class OtherAgent:
    def investigate(self, question: str, evidence: str) -> str:
        return f"{question} {evidence}"


class AgentTests(unittest.TestCase):
    def test_replace_agent(self):
        with (
            patch("sys.stdin", io.StringIO("超时")),
            patch("sys.stdout", new_callable=io.StringIO) as out,
            patch("sys.argv", ["opspilot", "为何慢"]),
        ):
            self.assertEqual(main(OtherAgent()), 0)
            self.assertEqual(out.getvalue(), "为何慢 超时\n")

    def run_cli(self, body, timeout=5):
        with tempfile.TemporaryDirectory() as directory:
            cli = Path(directory) / "codex"
            cli.write_text("#!/bin/sh\nset -eu\n" + body)
            cli.chmod(0o700)
            return CodexAgent(str(cli), timeout).investigate("为何慢", "连接超时")

    def test_codex(self):
        result = self.run_cli("""
test "$1" = exec
while test "$1" != --output-last-message; do shift; done
echo noise
cat > "$2"
""")
        self.assertIn("为何慢", result)
        self.assertIn("连接超时", result)
        self.assertNotIn("noise", result)

    def test_failures(self):
        for body, message in [
            ("exit 3", "退出码 3"),
            ("exit 0", "未返回报告"),
            ("exec sleep 5", "超时"),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(AgentError, message):
                self.run_cli(body, 0.5)
