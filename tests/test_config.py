import tempfile
import unittest
from pathlib import Path

from opspilot import UnsupportedCapability, WireProtocol
from opspilot.claude import ClaudeCodeAgent
from opspilot.codex import CodexAgent
from opspilot.config import load_agent


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "config.toml"
        self.path.write_text("""
agent = "claude"
timeout = 30
persist = true
[providers.codex]
name = "demo"
model = "a"
base_url = "https://example.invalid/v1"
api_key_env = "TEST_KEY"
[providers.claude]
name = "other"
model = "b"
base_url = "https://other.invalid"
api_key_env = "OTHER_KEY"
""")

    def test_agent_selection(self):
        agent = load_agent(self.path)
        self.assertIsInstance(agent, ClaudeCodeAgent)
        self.assertTrue(agent.persist)
        self.assertEqual(agent.timeout, 30)
        self.assertEqual(agent.provider.protocol, WireProtocol.ANTHROPIC_MESSAGES)
        other = load_agent(self.path, agent="codex", timeout=5, persist=False, model="custom")
        self.assertIsInstance(other, CodexAgent)
        self.assertFalse(other.persist)
        self.assertEqual(other.timeout, 5)
        self.assertEqual(other.provider.model, "custom")
        self.assertEqual(other.provider.api_key_env, "TEST_KEY")

    def test_endpoint_change(self):
        agent = load_agent(self.path, agent="codex", base_url="https://other.invalid")
        self.assertIsNone(agent.provider.api_key_env)

    def test_invalid_config(self):
        with self.assertRaises(UnsupportedCapability):
            load_agent(self.path, protocol="responses")
        for invalid in ["timeout = -1", 'persist = "false"', "[providers.codex]", "unknown = true"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.path.write_text(invalid)
                load_agent(self.path)
