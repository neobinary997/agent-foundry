"""Explicit loopback only. Exercise real SDKs through the public framework API."""

import asyncio
import threading
from pathlib import Path

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.config import builtin_runtimes
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runs import RunStatus
from agent_foundry.sessions import MemorySessionStore
from tests.demo_mcp import respond
from tests.sdk_smoke import Local, LoopbackCase

ALICE = CallContext("user", "alice", "red")
BOB = CallContext("user", "bob", "blue")
ROLES = {"amber": ALICE, "violet": BOB}
TOOLS = {role: {"pool_snapshot"} for role in ROLES}


class LifecycleModel(Local):
    def mcp(self, method, params):
        result = respond(method, params)
        if method == "tools/call":
            role = self.path.split("/")[1]
            self.server.calls.append((role, params["name"]))
            result["content"][0]["text"] = f"snapshot-{role}"
        return result

    def model(self, data):
        payload = str(data)
        role = next(r for r in ROLES if f"role-{r}" in payload)
        requests = self.server.requests[role]
        requests.append(payload)
        if "hold-amber" in payload or "timeout-amber" in payload:
            if self.server.barrier:
                self.server.barrier.wait()
            # Wait for the SDK to disconnect. A terminal record alone cannot prove shutdown.
            self.server.blocked.set()
            self.connection.settimeout(20)
            try:
                if not self.connection.recv(1):
                    self.server.closed.set()
            except ConnectionResetError:
                self.server.closed.set()
        elif "continue-violet" in payload:
            self.server.barrier.wait()
            if self.server.release.wait(20):
                self.reply(2, answer="continued-violet")
        elif len(requests) == 1:
            if self.server.barrier:
                self.server.barrier.wait()
            self.reply(1, service=role)
        else:
            # The provider cannot finish until the caller sees a live tool result.
            if self.server.barrier and not self.server.streamed[role].wait(10):
                self.send_error(400, "No live tool event")
                return
            self.reply(2, answer=f"answer-{role}")


class LifecycleCase(LoopbackCase):
    def setUp(self):
        home, self.server = self.loopback(LifecycleModel)
        self.root = Path(home)
        self.server.requests = {role: [] for role in ROLES}
        self.server.calls = []
        self.server.barrier = None
        self.server.streamed = {role: threading.Event() for role in ROLES}
        self.sessions = MemorySessionStore()
        self.revoked = set()
        self.server.blocked = threading.Event()
        self.server.closed = threading.Event()
        self.server.release = threading.Event()
        self.addCleanup(self.server.release.set)

    def framework(self, engine, *, timeout=25, persist=True, store=None):
        endpoint = f"http://127.0.0.1:{self.server.server_port}"
        protocol = {"codex": "responses", "claude": "anthropic-messages"}[engine]
        resources = self.root / "resources.toml"
        config = f"""
[providers.demo]
protocol = "{protocol}"
base_url = "{endpoint}"
model = "demo"
api_key_env = "TEST_KEY"
[skills]
directories = ["skills"]
"""
        paths = []
        for role in ROLES:
            config += f"""
[servers.{role}]
transport = "http"
url = "{endpoint}/{role}/mcp"
tools = ["pool_snapshot"]
"""
            skill = self.root / "skills" / role
            skill.mkdir(parents=True, exist_ok=True)
            (skill / "SKILL.md").write_text(
                f"---\nname: {role}\ndescription: Demo\n---\nguide-{role}"
            )
            (self.root / f"{role}.md").write_text(f"role-{role}")
            path = self.root / f"{role}.toml"
            paths.append(path)
            path.write_text(f"""
id = "{role}"
version = "1"
current = true
runtime = "{engine}"
provider = "demo"
instructions = "{role}.md"
timeout = {timeout}
persist = {str(persist).lower()}
skills = ["{role}"]
[tools]
{role} = ["pool_snapshot"]
""")
        resources.write_text(config)
        auth = Authorization(
            lambda ctx, _: ToolPolicy(TOOLS, TOOLS, {} if ctx in self.revoked else TOOLS)
        )
        return AgentFramework(
            AgentFactory(
                AgentRegistry.load(paths), ResourceCatalog.load(resources), builtin_runtimes(), auth
            ),
            store=store,
            sessions=self.sessions if store is None else None,
        )


class LifecycleSmoke(LifecycleCase):
    async def test_codex_isolation(self):
        await self.isolation("codex")

    async def test_claude_isolation(self):
        await self.isolation("claude")

    async def isolation(self, engine):
        api = self.framework(engine)
        self.server.barrier = threading.Barrier(2, timeout=15)

        async def stream(role, ctx):
            run = await api.get_agent(role, ctx).execute(f"start-{role}", ctx)
            events = []
            async for event in api.events(run.id, ctx):
                self.assertEqual(event.run_id, run.id)
                events.append(event)
                if event.kind == "tool_result":
                    self.server.streamed[role].set()
            result = await api.wait(run.id, ctx)
            self.assertEqual(tuple(events), result.events)
            return result

        results = await asyncio.gather(*(stream(role, ctx) for role, ctx in ROLES.items()))
        self.assertEqual([r.status for r in results], [RunStatus.COMPLETED] * 2, results)
        self.assertCountEqual(self.server.calls, [(role, "pool_snapshot") for role in ROLES])
        self.assertEqual(len({r.session_id for r in results}), 2)
        self.assertEqual(len({self.sessions.native_id(r.session_id) for r in results}), 2)
        directories = set()
        for role, run in zip(ROLES, results, strict=True):
            native = self.sessions.native_id(run.session_id)
            self.assertTrue(native)
            self.assertNotIn(native, repr(run))
            first, second = self.server.requests[role]
            self.assertIn(f"guide-{role}", first)
            self.assertIn(f"mcp__{role}", first)
            self.assertNotIn(f"snapshot-{role}", first)
            self.assertIn(f"snapshot-{role}", second)
            self.assertEqual(
                [e.text for e in run.events if e.kind == "message"], [f"answer-{role}"]
            )
            self.assertEqual([e.kind for e in run.events if e.tool], ["tool_call", "tool_result"])
            self.assertEqual({e.tool.server for e in run.events if e.tool}, {role})
            files = list((self.root / ".agent-foundry").rglob(f"*{native}.jsonl"))
            self.assertEqual(len(files), 1)
            directories.add(
                files[0].relative_to(self.root / ".agent-foundry" / "sessions").parts[0]
            )
            history = files[0].read_text()
            self.assertIn(f"start-{role}", history)
            for other in ROLES.keys() - {role}:
                for evidence in (first, second, repr(run), history):
                    self.assertNotIn(other, evidence)
        self.assertEqual(len(directories), 2)
        left, right = results
        amber = api.get_agent("amber", ALICE)
        violet = api.get_agent("violet", BOB)
        native = self.sessions.native_id(right.session_id)
        slow = await amber.resume(left.session_id, "hold-amber", ALICE)
        peer = await violet.resume(right.session_id, "continue-violet", BOB)
        self.assertTrue(await asyncio.to_thread(self.server.blocked.wait, 12))
        self.assertEqual(api.get_run(slow.id, ALICE).status, RunStatus.RUNNING)
        self.assertEqual(api.get_run(peer.id, BOB).status, RunStatus.RUNNING)
        for caller in (CallContext("user", "bob", "red"), CallContext("user", "alice", "blue")):
            await self.assert_denied(api, slow, caller)
        self.assertEqual((await api.cancel(slow.id, ALICE)).status, RunStatus.CANCELLED)
        self.server.release.set()
        continued = await api.wait(peer.id, BOB)
        self.assertEqual(continued.status, RunStatus.COMPLETED)
        self.assertEqual(continued.output, "continued-violet")
        self.assertEqual(continued.session_id, right.session_id)
        self.assertNotEqual(continued.id, right.id)
        self.assertEqual(self.sessions.native_id(continued.session_id), native)
        self.assertTrue(await asyncio.to_thread(self.server.closed.wait, 12))
        cancelled = await api.wait(slow.id, ALICE)
        self.assertEqual([e.kind for e in cancelled.events], ["pending", "started", "cancelled"])
        for role in ROLES:
            self.assertEqual(len(self.server.requests[role]), 3)
            followup = self.server.requests[role][-1]
            self.assertIn(f"start-{role}", followup)
            self.assertIn(f"answer-{role}", followup)
            self.assertIn(f"snapshot-{role}", followup)
            for other in ROLES.keys() - {role}:
                self.assertNotIn(other, followup)
        subscription = api.events(right.id, BOB)
        self.assertEqual((await anext(subscription)).kind, "pending")
        self.revoked.add(BOB)
        with self.assertRaises(PermissionError):
            await anext(subscription)
        await self.assert_denied(api, right, BOB)

    async def assert_denied(self, api, run, caller):
        with self.assertRaises(PermissionError):
            api.get_run(run.id, caller)
        with self.assertRaises(PermissionError):
            await anext(api.events(run.id, caller))
        with self.assertRaises(PermissionError):
            await api.wait(run.id, caller)
        with self.assertRaises(PermissionError):
            await api.cancel(run.id, caller)
        agent = api.get_agent(self.sessions.get(run.session_id).agent_id, caller)
        with self.assertRaises(PermissionError):
            await agent.resume(run.session_id, "forbidden", caller)

    async def test_codex_denied(self):
        await self.denied("codex")

    async def test_claude_denied(self):
        await self.denied("claude")

    async def denied(self, engine):
        self.revoked.add(ALICE)
        api = self.framework(engine, persist=False)
        agent = api.get_agent("amber", ALICE)
        run = await agent.execute("deny-amber", ALICE)
        done = await api.wait(run.id, ALICE)
        self.assertEqual(done.status, RunStatus.COMPLETED)
        self.assertIsNone(self.sessions.native_id(run.session_id))
        with self.assertRaisesRegex(ValueError, "persist"):
            await agent.resume(run.session_id, "forbidden", ALICE)
        first, second = self.server.requests["amber"]
        self.assertNotIn("mcp__amber", first)
        self.assertIn("pool_snapshot", second)
        self.assertNotIn("snapshot-amber", second)
        self.assertEqual(self.server.calls, [])

    async def test_codex_timeout(self):
        await self.timeout("codex")

    async def test_claude_timeout(self):
        await self.timeout("claude")

    async def timeout(self, engine):
        api = self.framework(engine, timeout=5)
        run = await api.get_agent("amber", ALICE).execute("timeout-amber", ALICE)
        done = await api.wait(run.id, ALICE)
        self.assertEqual(done.status, RunStatus.TIMEOUT)
        self.assertTrue(self.server.blocked.is_set())
        self.assertTrue(await asyncio.to_thread(self.server.closed.wait, 12))
        self.assertEqual([e.kind for e in done.events], ["pending", "started", "timeout"])
        self.assertIsNone(self.sessions.native_id(run.session_id))
        self.assertEqual(self.server.calls, [])
