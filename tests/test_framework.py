import asyncio
import tempfile
import unittest
from pathlib import Path

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runs import RunStatus
from agent_foundry.runtime import (
    AgentTimeout,
    Capabilities,
    Event,
    Result,
    Runtime,
    RuntimeRegistry,
    UnsupportedCapability,
    WireProtocol,
)


class FrameworkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        resources = root / "resources.toml"
        resources.write_text("""
[providers.demo]
model = "offline"
protocol = "responses"
base_url = "https://example.invalid"
[servers.shared]
transport = "http"
url = "https://example.invalid/mcp"
tools = ["read"]
""")
        calls = self.calls = []
        done = self.done = asyncio.Event()

        class Echo(Runtime):
            protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

            @property
            def capabilities(self):
                return Capabilities(stream=True, resume=True, mcp=True)

            async def execute(self, request):
                raise AssertionError("must not duplicate execution")

            async def stream(self, request, emit):
                calls.append((type(self).__name__, request.prompt, self.isolation.session_id))
                if request.prompt.endswith("unsupported"):
                    raise UnsupportedCapability("internal")
                if request.prompt.endswith("timeout"):
                    raise AgentTimeout("internal")
                if request.prompt.endswith("fail"):
                    raise RuntimeError("internal")
                emit(Event("started"))
                emit(Event("message", "working"))
                await done.wait()
                emit(Event("completed", "answer"))
                return Result("answer", "native-private")

        class Other(Echo):
            pass

        engines = RuntimeRegistry()
        paths = []
        for name, adapter in [("a", Echo), ("b", Other)]:
            engines.register(name, adapter)
            path = root / f"{name}.toml"
            paths.append(path)
            (root / f"{name}.md").write_text(f"role {name}")
            path.write_text(f"""
id = "{name}"
version = "1"
current = true
runtime = "{name}"
provider = "demo"
instructions = "{name}.md"
persist = true
[tools]
shared = ["read"]
""")
        self.owner = CallContext("user", "alice", "room")
        self.grants = {(self.owner, name): {"shared": {"read"}} for name in ("a", "b")}

        def resolve(context, name):
            tools = self.grants.get((context, name))
            platform = {"shared": {"read", "list"}}
            declared = {"shared": {"read", "inspect"}}
            return ToolPolicy(platform, declared, tools) if tools is not None else None

        self.framework = AgentFramework(
            AgentFactory(
                AgentRegistry.load(paths),
                ResourceCatalog.load(resources),
                engines,
                Authorization(resolve),
            )
        )

    async def test_submit_stream_wait_and_replay_use_one_execution(self):
        api, owner = self.framework, self.owner
        self.assertEqual(api.list_agents(owner), ("a", "b"))
        agent = api.get_agent("a", owner)
        run = await agent.execute("hello", owner)
        self.assertEqual(run.status, RunStatus.PENDING)
        stream = api.events(run.id, owner)
        async with asyncio.timeout(3):
            for expected in ("pending", "started", "message"):
                self.assertEqual((await anext(stream)).kind, expected)
            self.assertEqual(api.get_run(run.id, owner).status, RunStatus.RUNNING)
            self.done.set()
            final = await api.wait(run.id, owner)
            self.assertEqual([e.kind async for e in stream], ["completed"])
        self.assertEqual(final.output, "answer")
        self.assertNotIn("native-private", repr(final))
        self.assertEqual(tuple([e async for e in api.events(run.id, owner)]), final.events)
        second = await api.get_agent("b", owner).execute("world", owner)
        await api.wait(second.id, owner)
        self.assertNotEqual(run.session_id, second.session_id)
        self.assertEqual(
            self.calls,
            [
                ("Echo", "role a\n\nhello", run.session_id),
                ("Other", "role b\n\nworld", second.session_id),
            ],
        )

    async def test_ownership_scope_and_live_authorization_guard_every_read(self):
        api, owner = self.framework, self.owner
        self.done.set()
        agent = api.get_agent("a", owner)
        run = await agent.execute("hello", owner)
        await api.wait(run.id, owner)
        unauthorized = CallContext("user", "bob", "room")
        self.assertEqual(api.list_agents(unauthorized), ())
        with self.assertRaises(PermissionError):
            api.get_agent("a", unauthorized)
        with self.assertRaises(PermissionError):
            await agent.execute("test", unauthorized)
        for other in (
            unauthorized,
            CallContext("user", "alice", "other"),
            CallContext("service", "alice", "room"),
        ):
            self.grants[other, "a"] = self.grants[owner, "a"]
            for key in (run.id, "missing"):
                with self.assertRaisesRegex(PermissionError, "^无权访问执行记录$"):
                    api.get_run(key, other)
                with self.assertRaisesRegex(PermissionError, "^无权访问执行记录$"):
                    await anext(api.events(key, other))
                with self.assertRaises(PermissionError):
                    await api.wait(key, other)
        stream = api.events(run.id, owner)
        self.assertEqual((await anext(stream)).kind, "pending")
        self.grants[owner, "a"] = {}
        with self.assertRaises(PermissionError):
            await anext(stream)
        del self.grants[owner, "a"]
        with self.assertRaises(PermissionError):
            api.get_run(run.id, owner)
        with self.assertRaises(PermissionError):
            await agent.execute("revoked", owner)
        self.assertEqual(len(self.calls), 1)

    async def test_runtime_failures_are_queryable_and_never_fall_back(self):
        api, owner = self.framework, self.owner
        agent = api.get_agent("a", owner)
        for message, status, error in [
            ("unsupported", RunStatus.FAILED, "引擎不支持所需能力"),
            ("timeout", RunStatus.TIMEOUT, "执行超时"),
            ("fail", RunStatus.FAILED, "执行失败"),
        ]:
            run = await agent.execute(message, owner)
            async with asyncio.timeout(1):
                final = await api.wait(run.id, owner)
            self.assertEqual((final.status, final.error), (status, error))
            self.assertNotIn("internal", repr(final))
        self.assertEqual([call[0] for call in self.calls], ["Echo"] * 3)

    async def test_revocation_before_launch_blocks_runtime(self):
        api, owner = self.framework, self.owner
        agent = api.get_agent("a", owner)
        with self.assertRaises(ValueError):
            await agent.execute(" ", owner)
        run = await agent.execute("hello", owner)
        del self.grants[owner, "a"]
        await asyncio.sleep(0)
        self.assertEqual(self.calls, [])
        self.grants[owner, "a"] = {"shared": {"read"}}
        self.assertEqual(api.get_run(run.id, owner).status, RunStatus.FAILED)
