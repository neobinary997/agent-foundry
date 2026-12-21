import tempfile
import unittest
from pathlib import Path

from agent_foundry.claude import ClaudeCodeRuntime
from agent_foundry.codex import CodexRuntime
from agent_foundry.config import load_runtime
from agent_foundry.runtime import UnsupportedCapability, WireProtocol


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
        agent = load_runtime(self.path)
        self.assertIsInstance(agent, ClaudeCodeRuntime)
        self.assertTrue(agent.persist)
        self.assertEqual(agent.timeout, 30)
        self.assertEqual(agent.provider.protocol, WireProtocol.ANTHROPIC_MESSAGES)
        other = load_runtime(self.path, agent="codex", timeout=5, persist=False, model="custom")
        self.assertIsInstance(other, CodexRuntime)
        self.assertFalse(other.persist)
        self.assertEqual(other.timeout, 5)
        self.assertEqual(other.provider.model, "custom")
        self.assertEqual(other.provider.api_key_env, "TEST_KEY")

    def test_endpoint_change(self):
        agent = load_runtime(self.path, agent="codex", base_url="https://other.invalid")
        self.assertIsNone(agent.provider.api_key_env)

    def test_invalid_config(self):
        with self.assertRaises(UnsupportedCapability):
            load_runtime(self.path, protocol="responses")
        for invalid in ["timeout = -1", 'persist = "false"', "[providers.codex]", "unknown = true"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.path.write_text(invalid)
                load_runtime(self.path)

    def test_shared_extensions(self):
        skill = self.path.parent / "skills" / "pool-check"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: pool-check\ndescription: 连接池\n---\n检查排队")
        self.path.write_text("""
[skills]
directories=["skills"]
[mcp.demo]
transport="stdio"
command="python"
args=["demo.py"]
tools=["snapshot"]
[mcp.metrics]
transport="http"
url="http://localhost:8000/mcp"
tools=["query"]
[mcp.off]
enabled=false
""")
        first = load_runtime(self.path, agent="codex")
        second = load_runtime(self.path, agent="claude")
        self.assertEqual(first.skills, second.skills)
        self.assertEqual(first.servers, second.servers)
        self.assertEqual(first.skills[0].name, "pool-check")
        self.assertEqual(first.servers[0].cwd, self.path.parent.resolve())
        self.assertEqual([s.name for s in first.servers], ["demo", "metrics"])

    def test_reject_unsafe_mcp(self):
        for fields in [
            'transport="stdio"\ncommand="test"',
            'transport="stdio"\ncommand="test"\ntools=["*"]',
            'transport="http"\nurl="https://user@example.invalid"\ntools=["test"]',
            'transport="http"\nurl="http://example.invalid"\ntools=["test"]',
        ]:
            self.path.write_text("[mcp.demo]\n" + fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                load_runtime(self.path)

    def test_skills_reject_duplicates_and_invalid_metadata(self):
        folder = self.path.parent / "skills" / "demo"
        folder.mkdir(parents=True)
        for directories, metadata in [
            ('["skills","skills"]', "name: demo"),
            ('["skills"]', "name: other"),
            ('["skills"]', "name: demo\nhooks: example"),
        ]:
            self.path.write_text(f"[skills]\ndirectories={directories}")
            (folder / "SKILL.md").write_text(f"---\n{metadata}\ndescription: check\n---\ncheck")
            with self.assertRaises(ValueError):
                load_runtime(self.path)
