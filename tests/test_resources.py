import tempfile
import unittest
from pathlib import Path

from agent_foundry.provider import WireProtocol
from agent_foundry.resources import ResourceCatalog


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "resources.toml"

    def test_protocol_is_selected_by_resource_id(self):
        self.config.write_text("""
[providers.first]
model = "a"
protocol = "responses"
base_url = "https://example.invalid/v1"
api_key_env = "DEMO_KEY"
[providers.second]
model = "b"
protocol = "responses"
base_url = "https://example.invalid/v1"
[providers.messages]
model = "a"
protocol = "anthropic-messages"
base_url = "https://example.invalid/messages"
""")
        resources = ResourceCatalog.load(self.config)
        first = resources.provider("first")
        self.assertEqual(first.name, "first")
        self.assertEqual(first.api_key_env, "DEMO_KEY")
        self.assertEqual(first.protocol, WireProtocol.OPENAI_RESPONSES)
        self.assertEqual(resources.provider("second").model, "b")
        self.assertEqual(resources.provider("messages").protocol, WireProtocol.ANTHROPIC_MESSAGES)
        with self.assertRaises(ValueError):
            resources.provider("codex")

    def test_servers_and_shared_skills_are_resolved_on_demand(self):
        folder = self.root / "skills" / "demo"
        folder.mkdir(parents=True)
        source = folder / "SKILL.md"
        source.write_text("---\nname: demo\ndescription: test\n---\nfirst")
        self.config.write_text("""
[servers.local]
transport = "stdio"
command = "./missing"
tools = ["read"]
[servers.remote]
transport = "http"
url = "http://localhost:8001/mcp"
tools = ["read", "list"]
[servers.disabled]
enabled = false
[skills]
directories = ["skills"]
""")
        resources = ResourceCatalog.load(self.config)
        self.assertEqual(resources.server("local").command, str(self.root.resolve() / "missing"))
        self.assertEqual(resources.server("local").tools, ("read",))
        self.assertEqual(resources.server("remote").tools, ("read", "list"))
        self.assertEqual(resources.server("remote").url, "http://localhost:8001/mcp")
        first = resources.skill("demo")
        source.write_text("changed")
        self.assertIs(resources.skill("demo"), first)
        self.assertIn("first", first.document)
        with self.assertRaises(ValueError):
            resources.server("disabled")
        with self.assertRaises(ValueError):
            resources.skill("absent")

    def test_invalid_resources_fail_without_echoing_values(self):
        provider = """
[providers.first]
model = "a"
protocol = "responses"
base_url = "https://example.invalid/v1"
"""
        for invalid in (
            provider + provider,
            provider.replace("example", "synthetic@example"),
            provider.replace("invalid/v1", "invalid:synthetic/v1"),
            '[servers.demo]\ntransport="http"\nurl="https://example.invalid:synthetic"\ntools=["read"]',
            provider.replace("responses", "synthetic"),
            provider + 'api_key = "synthetic"',
            'providers = "synthetic"',
            '[other]\nkey = "synthetic"',
            '[servers.demo]\ntransport="stdio"\ncommand="synthetic"\ntools=["*"]',
            '[skills]\ndirectories=["absent"]',
        ):
            self.config.write_text(invalid)
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError) as error:
                    ResourceCatalog.load(self.config)
                self.assertNotIn("synthetic", str(error.exception))

    def test_reject_invalid_metadata_and_duplicate_skills(self):
        folder = self.root / "skills" / "demo"
        folder.mkdir(parents=True)
        source = folder / "SKILL.md"
        self.config.write_text('[skills]\ndirectories=["skills"]')
        source.write_text("---\nname: demo\ndescription: test\nhooks: unsafe\n---\nfirst")
        with self.assertRaises(ValueError):
            ResourceCatalog.load(self.config)
        source.write_text("---\nname: demo\ndescription: test\n---\nfirst")
        self.config.write_text('[skills]\ndirectories=["skills", "skills"]')
        with self.assertRaises(ValueError):
            ResourceCatalog.load(self.config)

    def test_server_summary_omits_command_arguments(self):
        self.config.write_text("""
[servers.demo]
transport = "stdio"
command = "./synthetic"
args = ["synthetic"]
tools = ["read"]
""")
        server = ResourceCatalog.load(self.config).server("demo")
        self.assertNotIn("synthetic", repr(server))
