import tempfile
import unittest
from pathlib import Path

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runtime import Capabilities, Runtime, RuntimeRegistry, WireProtocol


class Echo(Runtime):
    protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

    @property
    def capabilities(self):
        return Capabilities(stream=True, mcp=True, skills=True, resume=self.persist)

    async def execute(self, request):
        raise AssertionError("组装阶段不能执行请求")


class Messages(Echo):
    protocols = frozenset({WireProtocol.ANTHROPIC_MESSAGES})


class Limited(Echo):
    @property
    def capabilities(self):
        return Capabilities()


class FactoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        skill = self.root / "skills" / "demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: demo\ndescription: example\n---\ntext")
        path = self.root / "resources.toml"
        path.write_text("""
[providers.first]
model = "a"
protocol = "responses"
base_url = "https://example.invalid/v1"
[providers.second]
model = "b"
protocol = "anthropic-messages"
base_url = "https://example.invalid/messages"
[servers.shared]
transport = "http"
url = "https://example.invalid/mcp"
tools = ["read", "list", "status"]
[skills]
directories = ["skills"]
""")
        self.resources = ResourceCatalog.load(path)
        self.runtimes = RuntimeRegistry()
        self.runtimes.register("echo", Echo)
        self.runtimes.register("messages", Messages)
        self.alice = CallContext("user", "alice", "group-a")
        self.bob = CallContext("user", "bob", "group-a")
        self.grants = {(self.alice, name): {} for name in ("a", "b", "c")}

        def resolve(ctx, agent_id):
            tools = self.grants.get((ctx, agent_id))
            return ToolPolicy(tools, tools, tools) if tools is not None else None

        self.policy = Authorization(resolve)

    def definition(self, name, runtime="echo", provider="first", extra=""):
        path = self.root / f"{name}.toml"
        (self.root / f"{name}.md").write_text(f"Instructions for {name}")
        path.write_text(f"""
id = "{name}"
version = "1"
current = true
instructions = "{name}.md"
runtime = "{runtime}"
provider = "{provider}"
timeout = 13
{extra}
""")
        return path

    def factory(self, *paths):
        return AgentFactory(AgentRegistry.load(paths), self.resources, self.runtimes, self.policy)

    def test_same_interface_resolves_shared_and_distinct_engines(self):
        factory = self.factory(
            self.definition("a"), self.definition("b"), self.definition("c", "messages", "second")
        )
        for name, engine, model in [("a", Echo, "a"), ("b", Echo, "a"), ("c", Messages, "b")]:
            with self.subTest(name=name):
                agent = factory.get_agent(name, self.alice)
                self.assertEqual(agent.definition.instructions, f"Instructions for {name}")
                run = agent.prepare(self.alice)
                self.assertIs(type(run.runtime), engine)
                self.assertEqual(run.runtime.provider.model, model)
                self.assertEqual(run.runtime.timeout, 13)
                self.assertEqual(run.access.agent_id, name)
                self.assertIsNot(run.runtime, agent.prepare(self.alice).runtime)

    def test_reload_does_not_change_another_instance_or_fallback_on_a_bad_version(self):
        a = self.definition("a")
        b = self.definition("b")
        original = self.factory(a, b).get_agent("a", self.alice)
        a.write_text(a.read_text().replace('version = "1"', 'version = "2"'))
        self.definition("b", provider="missing")
        factory = self.factory(a, b)
        with self.assertRaises(ValueError):
            factory.get_agent("b", self.alice)
        with self.assertRaises(ValueError):
            factory.get_agent("a", self.alice, version="1")
        self.assertEqual(factory.get_agent("a", self.alice).definition.version, "2")
        self.assertEqual(original.definition.version, "1")
        self.assertEqual(original.prepare(self.alice).runtime.provider.name, "first")

    def test_list_lookup_and_reuse_all_require_current_agent_permission(self):
        self.grants[self.bob, "b"] = {}
        factory = self.factory(self.definition("a"), self.definition("b"))
        self.assertEqual(factory.list_agents(self.alice), ("a", "b"))
        self.assertEqual(factory.list_agents(self.bob), ("b",))
        with self.assertRaises(PermissionError):
            factory.get_agent("a", self.bob)
        a = factory.get_agent("a", self.alice)
        del self.grants[self.alice, "a"]
        for context in (self.alice, self.bob):
            with self.subTest(context=context), self.assertRaises(PermissionError):
                a.prepare(context)

    def test_shared_resources_do_not_transfer_tool_grants(self):
        self.grants[self.alice, "a"] = {"shared": {"read", "status"}, "other": {"read"}}
        self.grants[self.bob, "a"] = {"shared": {"list"}}
        self.grants[self.alice, "b"] = {"shared": {"read"}}
        factory = self.factory(
            self.definition("a", extra='skills = ["demo"]\n[tools]\nshared = ["read", "list"]'),
            self.definition("b", extra='skills = ["demo"]\n[tools]\nshared = ["status"]'),
        )
        a = factory.get_agent("a", self.alice)
        alice = a.prepare(self.alice)
        bob = a.prepare(self.bob)
        self.assertIs(alice.runtime.isolation.access, alice.access)
        self.assertIs(bob.runtime.isolation.access, bob.access)
        self.assertNotEqual(alice.runtime.isolation.session_id, bob.runtime.isolation.session_id)
        other = factory.get_agent("b", self.alice).prepare(self.alice)
        self.assertEqual(alice.runtime.skills[0].name, "demo")
        self.assertEqual(other.runtime.skills, alice.runtime.skills)
        self.assertEqual(other.runtime.servers, ())
        self.assertEqual(bob.runtime.servers[0].tools, ("list",))
        self.assertEqual(alice.runtime.servers[0].tools, ("read",))
        self.assertEqual(alice.access.tools, {"shared": {"read"}})
        self.grants[self.alice, "a"] = {"shared": {"list"}}
        self.assertEqual(alice.access.tools, {})
        self.assertEqual(a.prepare(self.alice).access.tools, {"shared": {"list"}})

    def test_bad_bindings_identify_definition_version_and_field_before_use(self):
        for field, options in [
            ("runtime", {"runtime": "missing"}),
            ("provider", {"provider": "missing"}),
            ("provider", {"provider": "second"}),
            ("skills", {"extra": 'skills = ["missing"]'}),
            ("tools.absent", {"extra": '[tools]\nabsent = ["read"]'}),
            ("tools.shared", {"extra": '[tools]\nshared = ["not-registered"]'}),
        ]:
            factory = self.factory(self.definition("a", **options))
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, f"a@1 {field}"):
                factory.get_agent("a", self.alice)

    def test_required_capabilities_are_checked_even_for_a_principal_without_tools(self):
        self.runtimes.register("limited", Limited)
        for field, extra in [
            ("runtime", ""),
            ("tools", '[tools]\nshared = ["read"]'),
            ("skills", 'skills = ["demo"]'),
            ("persist", "persist = true"),
        ]:
            factory = self.factory(self.definition("a", runtime="limited", extra=extra))
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, f"a@1 {field}"):
                factory.get_agent("a", self.alice)
