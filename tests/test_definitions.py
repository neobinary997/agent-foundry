import tempfile
import unittest
from pathlib import Path

from agent_foundry.definitions import AgentRegistry


class DefinitionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def definition(self, name, version, current=False):
        folder = self.root / name / version
        folder.mkdir(parents=True)
        (folder / "role.md").write_text(f"{name} {version}")
        path = folder / "agent.toml"
        path.write_text(f"""
id = "{name}"
version = "{version}"
current = {str(current).lower()}
instructions = "role.md"
runtime = "codex"
provider = "local"
skills = ["pool-check"]
timeout = 30
persist = true
[tools]
demo = ["read"]
""")
        return path

    def test_explicit_version_and_current_are_independent_of_order(self):
        a = self.definition("a", "2", True)
        old = self.definition("a", "1")
        b = self.definition("b", "1", True)
        for paths in ((a, b, old), (old, b, a)):
            registry = AgentRegistry.load(paths)
            self.assertEqual(registry.get("a").instructions, "a 2")
            self.assertEqual(registry.get("b").instructions, "b 1")
            snapshot = registry.get("a", "1")
            self.assertEqual(snapshot.instructions, "a 1")
            self.assertEqual((snapshot.runtime, snapshot.provider), ("codex", "local"))
            self.assertEqual(snapshot.skills, ("pool-check",))
            self.assertEqual(snapshot.tools, {"demo": {"read"}})
            self.assertEqual((snapshot.timeout, snapshot.persist), (30, True))

    def test_failed_reload_preserves_immutable_snapshot(self):
        a = self.definition("a", "1", True)
        registry = AgentRegistry.load([a])
        snapshot = registry.get("a")
        (a.parent / "role.md").write_text("changed")
        self.assertEqual(AgentRegistry.load([a]).get("a").instructions, "changed")
        with self.assertRaises(TypeError):
            snapshot.tools["demo"] = frozenset({"other"})
        for paths in ([a, a], [a, self.definition("a", "2", True)], [self.definition("a", "3")]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                AgentRegistry.load(paths)
        with self.assertRaises(ValueError):
            registry.get("a", "missing")
        self.assertEqual(registry.get("a").instructions, "a 1")

    def test_reject_invalid_policy_and_inline_resources(self):
        path = self.definition("a", "1", True)
        source = path.read_text()
        for original, invalid in [
            ('id = "a"', 'id = ""'),
            ('version = "1"', "version = 1"),
            ("role.md", "missing.md"),
            ("timeout = 30", "timeout = nan"),
            ("timeout = 30", "timeout = true"),
            ("timeout = 30", "timeout = -1"),
            ("persist = true", 'persist = "false"'),
            ("current = true", 'current = "false"'),
            ('["read"]', '["*"]'),
            ('["pool-check"]', '"pool-check"'),
            ("[tools]", 'command = "unsafe"'),
            ("[tools]", 'api_key = "synthetic"'),
        ]:
            path.write_text(source.replace(original, invalid))
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                AgentRegistry.load([path])
