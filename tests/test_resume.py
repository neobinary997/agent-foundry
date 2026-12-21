import asyncio
import tempfile
import unittest
from pathlib import Path

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runtime import Capabilities, Result, Runtime, RuntimeRegistry, WireProtocol
from agent_foundry.sessions import MemorySessionStore


class ResumeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.owner = CallContext("user", "alice", "room")
        self.grants = {"shared": {"read"}}
        self.calls = []

        def resolve(context, name):
            allowed = {"shared": {"read", "list"}}
            return ToolPolicy(allowed, allowed, self.grants) if self.grants is not None else None

        self.authorization = Authorization(resolve)
        calls = self.calls
        tools = self.tools = []

        class Echo(Runtime):
            protocols = frozenset({WireProtocol.OPENAI_RESPONSES})
            supports_resume = True

            @property
            def capabilities(self):
                return Capabilities(stream=True, resume=self.supports_resume, mcp=True)

            async def execute(self, request):
                raise AssertionError("unexpected execute")

            async def stream(self, request, emit):
                calls.append((None, self.isolation.session_id))
                return Result(request.prompt, "native-private")

            async def resume(self, native_session_id, request, emit=None):
                calls.append((native_session_id, self.isolation.session_id))
                tools.append((self.servers[0].tools, self.isolation.access.tools))
                return Result(request.prompt, native_session_id)

        self.adapter = Echo
        self.sessions = MemorySessionStore()
        self.api = self.framework()
        self.agent = self.api.get_agent("a", self.owner)

    def framework(self, *, versions=("1",), model="offline", role="role", persist=True):
        resources = self.root / "resources.toml"
        resources.write_text(f"""
[providers.demo]
model = "{model}"
protocol = "responses"
base_url = "https://example.invalid"
[servers.shared]
transport = "http"
url = "https://example.invalid/mcp"
tools = ["read", "list"]
""")
        paths = []
        for agent_id in ("a", "b"):
            for version in versions:
                path = self.root / f"{agent_id}-{version}.toml"
                paths.append(path)
                path.with_suffix(".md").write_text(f"{role} {version}")
                path.write_text(f"""
id = "{agent_id}"
version = "{version}"
current = {str(version == versions[-1]).lower()}
runtime = "echo"
provider = "demo"
instructions = "{path.stem}.md"
persist = {str(persist).lower()}
[tools]
shared = ["read", "list"]
""")
        engines = RuntimeRegistry()
        engines.register("echo", self.adapter)
        return AgentFramework(
            AgentFactory(
                AgentRegistry.load(paths),
                ResourceCatalog.load(resources),
                engines,
                self.authorization,
            ),
            sessions=self.sessions,
        )

    async def start(self):
        run = await self.agent.execute("one", self.owner)
        return await self.api.wait(run.id, self.owner)

    async def test_two_followups_keep_one_session_and_three_independent_results(self):
        first = await self.start()
        runs = [first]
        for message in ("two", "three"):
            run = await self.agent.resume(first.session_id, message, self.owner)
            runs.append(await self.api.wait(run.id, self.owner))
        self.assertEqual(len({run.id for run in runs}), 3)
        self.assertEqual({run.session_id for run in runs}, {first.session_id})
        self.assertEqual(
            [self.api.get_run(run.id, self.owner).output for run in runs],
            ["role 1\n\none", "role 1\n\ntwo", "role 1\n\nthree"],
        )
        self.assertEqual(
            self.calls, [(None, first.session_id)] + [("native-private", first.session_id)] * 2
        )
        self.assertNotIn("native-private", repr(runs))

    async def test_new_agent_handle_resumes_original_definition_only(self):
        first = await self.start()
        api = self.framework(versions=("1", "2"))
        agent = api.get_agent("a", self.owner)
        followup = await agent.resume(first.session_id, "two", self.owner)
        self.assertEqual((await api.wait(followup.id, self.owner)).output, "role 1\n\ntwo")
        new = await agent.execute("three", self.owner)
        self.assertEqual((await api.wait(new.id, self.owner)).output, "role 2\n\nthree")
        replacement = self.framework(versions=("2",)).get_agent("a", self.owner)
        with self.assertRaisesRegex(ValueError, "版本"):
            await replacement.resume(first.session_id, "four", self.owner)
        self.assertEqual(len(self.calls), 3)

    async def test_resume_rejects_changed_role_provider_or_runtime_under_same_name(self):
        first = await self.start()

        class Other(self.adapter):
            pass

        changed_role = self.framework(role="other")
        changed_model = self.framework(model="replacement")
        self.adapter = Other
        for api in (changed_role, changed_model, self.framework()):
            with self.assertRaisesRegex(ValueError, "配置"):
                await api.get_agent("a", self.owner).resume(first.session_id, "two", self.owner)
        self.assertEqual(self.calls, [(None, first.session_id)])

    async def test_resume_rechecks_original_scope_and_never_increases_authority(self):
        class GuardedStore(MemorySessionStore):
            readable = False

            def native_id(self, session_id):
                if not self.readable:
                    raise AssertionError("unauthorized native mapping read")
                return super().native_id(session_id)

        self.sessions = GuardedStore()
        self.api = self.framework()
        self.agent = self.api.get_agent("a", self.owner)
        first = await self.start()
        for agent_id, context in (
            ("a", CallContext("user", "bob", "room")),
            ("a", CallContext("user", "alice", "other")),
            ("a", CallContext("service", "alice", "room")),
            ("b", self.owner),
        ):
            agent = self.api.get_agent(agent_id, context)
            with self.assertRaises(PermissionError):
                await agent.resume(first.session_id, "two", context)
        for grants in ({}, None):
            self.grants = grants
            with self.assertRaises(PermissionError):
                await self.agent.resume(first.session_id, "two", self.owner)
        self.assertEqual(self.calls, [(None, first.session_id)])
        self.grants = {"shared": {"read", "list"}}
        self.sessions.readable = True
        run = await self.agent.resume(first.session_id, "two", self.owner)
        await self.api.wait(run.id, self.owner)
        self.assertEqual(self.tools, [(("read",), {"shared": {"read"}})])

    async def test_disabled_persistence_or_lost_resume_support_does_not_start_over(self):
        ephemeral = self.framework(persist=False)
        agent = ephemeral.get_agent("a", self.owner)
        run = await agent.execute("one", self.owner)
        await ephemeral.wait(run.id, self.owner)
        with self.assertRaisesRegex(ValueError, "persist"):
            await agent.resume(run.session_id, "two", self.owner)
        first = await self.start()
        self.adapter.supports_resume = False
        with self.assertRaisesRegex(ValueError, "恢复会话"):
            await self.agent.resume(first.session_id, "two", self.owner)
        self.assertEqual(self.calls, [(None, run.session_id), (None, first.session_id)])

    async def test_concurrent_followup_rejected_until_slot_released(self):
        first = await self.start()
        second = await self.agent.resume(first.session_id, "two", self.owner)
        with self.assertRaisesRegex(RuntimeError, "会话"):
            await self.agent.resume(first.session_id, "conflict", self.owner)
        await self.api.wait(second.id, self.owner)
        third = await self.agent.resume(first.session_id, "three", self.owner)
        await self.api.wait(third.id, self.owner)
        self.assertEqual(len(self.calls), 3)

    async def test_separate_frameworks_share_one_reservation_per_session(self):
        first = await self.start()
        other = self.framework(versions=("1", "2"))
        agent = other.get_agent("a", self.owner)
        second = await self.agent.resume(first.session_id, "two", self.owner)
        with self.assertRaisesRegex(RuntimeError, "会话"):
            await agent.resume(first.session_id, "conflict", self.owner)
        await self.api.cancel(second.id, self.owner)
        third = await agent.resume(first.session_id, "three", self.owner)
        await other.wait(third.id, self.owner)
        self.assertEqual(len(self.calls), 2)

    async def test_missing_mapping_never_falls_back_to_a_new_session(self):
        first = await self.start()
        self.sessions.save_native_id(first.session_id, None)
        with self.assertRaisesRegex(ValueError, "原生会话"):
            await self.agent.resume(first.session_id, "two", self.owner)
        self.assertEqual(self.calls, [(None, first.session_id)])

    async def test_cancel_does_not_release_session_until_runtime_cleanup_finishes(self):
        started, cleaning, release, cleaned = (asyncio.Event() for _ in range(4))

        class SlowCleanup(self.adapter):
            async def resume(self, native_session_id, request, emit=None):
                if request.prompt.endswith("slow"):
                    started.set()
                    try:
                        await release.wait()
                    finally:
                        cleaning.set()
                        await release.wait()
                        cleaned.set()
                return await super().resume(native_session_id, request, emit)

        self.adapter = SlowCleanup
        self.api = self.framework()
        self.agent = self.api.get_agent("a", self.owner)
        first = await self.start()
        async with asyncio.timeout(3):
            second = await self.agent.resume(first.session_id, "slow", self.owner)
            try:
                await started.wait()
                await self.api.cancel(second.id, self.owner)
                await cleaning.wait()
                with self.assertRaisesRegex(RuntimeError, "会话"):
                    await self.agent.resume(first.session_id, "conflict", self.owner)
            finally:
                release.set()
            await cleaned.wait()
            third = await self.agent.resume(first.session_id, "three", self.owner)
            self.assertEqual((await self.api.wait(third.id, self.owner)).output, "role 1\n\nthree")
