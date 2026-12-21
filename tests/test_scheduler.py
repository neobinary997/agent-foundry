import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runs import RunStatus
from agent_foundry.runtime import (
    Capabilities,
    Event,
    Result,
    Runtime,
    RuntimeRegistry,
    WireProtocol,
)


class SchedulerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "role.md").write_text("offline")
        definition = root / "agent.toml"
        definition.write_text("""
id = "test"
version = "1"
current = true
runtime = "local"
provider = "demo"
instructions = "role.md"
timeout = 10
""")
        resources = root / "resources.toml"
        resources.write_text("""
[providers.demo]
model = "offline"
protocol = "responses"
base_url = "https://example.invalid"
""")
        test = self
        self.calls = []
        self.release = asyncio.Event()
        self.addCleanup(self.release.set)

        class Blocking(Runtime):
            protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

            @property
            def capabilities(self):
                return Capabilities(stream=True)

            async def execute(self, request):
                raise AssertionError("stream only")

            async def stream(self, request, emit):
                message = request.prompt.splitlines()[-1]
                test.calls.append(message)
                return await test.respond(message, emit)

        engines = RuntimeRegistry()
        engines.register("local", Blocking)
        self.owner = CallContext("user", "alice", "room")
        self.allowed = True
        self.factory = AgentFactory(
            AgentRegistry.load([definition]),
            ResourceCatalog.load(resources),
            engines,
            Authorization(lambda ctx, name: ToolPolicy({}, {}, {}) if self.allowed else None),
        )

    async def respond(self, message, emit):
        await self.release.wait()
        return Result(message)

    def advance(self, seconds):
        loop = asyncio.get_running_loop()
        now = loop.time
        self.enterContext(patch.object(loop, "slow_callback_duration", 60))
        self.enterContext(patch.object(loop, "time", lambda: now() + seconds))

    async def test_limit_fifo_full_and_recovery(self):
        api = AgentFramework(self.factory, max_concurrency=2, max_queue=2)
        agent = api.get_agent("test", self.owner)
        runs = [await agent.execute(message, self.owner) for message in "abcd"]
        with self.assertRaises(asyncio.QueueFull):
            await agent.execute("overflow", self.owner)
        await asyncio.sleep(0)
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(api.get_run(runs[2].id, self.owner).status, RunStatus.PENDING)
        self.release.set()
        async with asyncio.timeout(2):
            for run in runs:
                self.assertEqual((await api.wait(run.id, self.owner)).output, run.input)
            last = await agent.execute("e", self.owner)
            await api.wait(last.id, self.owner)
        self.assertEqual(self.calls, list("abcde"))

    async def test_cancel_pending_or_queued_frees_capacity_and_never_starts(self):
        api = AgentFramework(self.factory, max_concurrency=1, max_queue=1)
        agent = api.get_agent("test", self.owner)
        first = await agent.execute("first", self.owner)
        queued = await agent.execute("queued", self.owner)
        for run in (queued, first):
            final = await api.cancel(run.id, self.owner)
            self.assertEqual(final.status, RunStatus.CANCELLED)
            self.assertEqual([e.kind for e in final.events], ["pending", "cancelled"])
            self.assertEqual(await api.cancel(run.id, self.owner), final)
        self.release.set()
        alive = await agent.execute("alive", self.owner)
        async with asyncio.timeout(2):
            final = await api.wait(alive.id, self.owner)
        self.assertEqual(final.status, RunStatus.COMPLETED)
        self.assertEqual(await api.cancel(alive.id, self.owner), final)
        self.assertEqual(self.calls, ["alive"])

    async def test_queue_timeout_wakes_waiters_and_never_calls_runtime(self):
        api = AgentFramework(self.factory, max_concurrency=1, max_queue=1, queue_timeout=3)
        agent = api.get_agent("test", self.owner)
        first = await agent.execute("first", self.owner)
        queued = await agent.execute("queued", self.owner)
        await asyncio.sleep(0)
        self.advance(4)
        async with asyncio.timeout(2):
            final = await api.wait(queued.id, self.owner)
        self.assertEqual(final.status, RunStatus.TIMEOUT)
        self.assertIsNone(final.started_at)
        self.assertEqual([e.kind for e in final.events], ["pending", "timeout"])
        self.assertEqual(api.get_run(first.id, self.owner).status, RunStatus.RUNNING)
        next_run = await agent.execute("next", self.owner)
        self.release.set()
        async with asyncio.timeout(2):
            await api.wait(next_run.id, self.owner)
        self.assertEqual(self.calls, ["first", "next"])

    async def test_runtime_timeout_wins_over_late_result_and_releases_after_cleanup(self):
        interrupted = asyncio.Event()

        async def respond(message, emit):
            if message == "slow":
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    interrupted.set()
                    await self.release.wait()
                    emit(Event("message", "late"))
            return Result(message)

        self.respond = respond
        api = AgentFramework(self.factory, max_concurrency=1)
        agent = api.get_agent("test", self.owner)
        slow = await agent.execute("slow", self.owner)
        next_run = await agent.execute("next", self.owner)
        await asyncio.sleep(0)
        self.advance(11)
        async with asyncio.timeout(2):
            await interrupted.wait()
        final = await api.cancel(slow.id, self.owner)
        self.assertEqual(final.status, RunStatus.TIMEOUT)
        self.assertEqual([e.kind for e in final.events], ["pending", "started", "timeout"])
        self.assertEqual(self.calls, ["slow"])
        self.release.set()
        async with asyncio.timeout(2):
            self.assertEqual((await api.wait(next_run.id, self.owner)).output, "next")
        self.assertEqual(await api.wait(slow.id, self.owner), final)
        self.assertEqual(self.calls, ["slow", "next"])

    async def test_authorized_cancel_interrupts_only_target_and_reaps_resources(self):
        started = asyncio.Event()
        stopping = asyncio.Event()
        cleanup = asyncio.Event()
        self.addCleanup(cleanup.set)

        async def respond(message, emit):
            if message == "worker":
                with tempfile.TemporaryDirectory() as work:
                    self.work = Path(work)
                    self.process = await asyncio.create_subprocess_exec(
                        sys.executable,
                        "-I",
                        "-c",
                        "import sys; sys.stdin.read()",
                        stdin=asyncio.subprocess.PIPE,
                        env={},
                        cwd=work,
                    )
                    try:
                        started.set()
                        await self.process.wait()
                    except asyncio.CancelledError:
                        stopping.set()
                        await cleanup.wait()
                        raise
                    finally:
                        if self.process.returncode is None:
                            self.process.terminate()
                            await self.process.wait()
            if message == "other":
                await self.release.wait()
            return Result(message)

        self.respond = respond
        api = AgentFramework(self.factory, max_concurrency=2)
        agent = api.get_agent("test", self.owner)
        worker, other, queued = [
            await agent.execute(message, self.owner) for message in ("worker", "other", "queued")
        ]
        async with asyncio.timeout(5):
            await started.wait()
            for run in (worker, queued):
                for unauthorized in (
                    CallContext("user", "bob", "room"),
                    CallContext("user", "alice", "other"),
                ):
                    with self.assertRaises(PermissionError):
                        await api.cancel(run.id, unauthorized)
                self.allowed = False
                with self.assertRaises(PermissionError):
                    await api.cancel(run.id, self.owner)
                self.allowed = True
            with self.assertRaises(PermissionError):
                await api.cancel("unknown", self.owner)
            self.assertFalse(stopping.is_set())
            final = await api.cancel(worker.id, self.owner)
            self.assertEqual(final.status, RunStatus.CANCELLED)
            await stopping.wait()
            self.assertEqual(await api.cancel(worker.id, self.owner), final)
            self.assertIsNone(self.process.returncode)
            self.assertTrue(self.work.exists())
            self.assertEqual(api.get_run(queued.id, self.owner).status, RunStatus.PENDING)
            cleanup.set()
            self.assertEqual((await api.wait(queued.id, self.owner)).output, "queued")
            self.assertIsNotNone(self.process.returncode)
            self.assertFalse(self.work.exists())
            self.assertEqual(api.get_run(other.id, self.owner).status, RunStatus.RUNNING)
            self.release.set()
            self.assertEqual((await api.wait(other.id, self.owner)).output, "other")
        self.assertEqual(self.calls, ["worker", "other", "queued"])
        self.assertEqual(await api.wait(worker.id, self.owner), final)

    async def test_invalid_limits_fail_fast_and_zero_queue_rejects_waiting(self):
        for name, invalid in (
            ("max_concurrency", (False, 0, -1, 1.5)),
            ("max_queue", (True, -1, 0.5)),
            ("queue_timeout", (False, 0, -1, float("nan"), float("inf"))),
        ):
            for value in invalid:
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    AgentFramework(self.factory, **{name: value})
        api = AgentFramework(self.factory, max_concurrency=1, max_queue=0)
        agent = api.get_agent("test", self.owner)
        first = await agent.execute("first", self.owner)
        with self.assertRaises(asyncio.QueueFull):
            await agent.execute("second", self.owner)
        await api.cancel(first.id, self.owner)
        self.assertEqual(self.calls, [])

    async def test_overdue_completion_cannot_beat_a_delayed_timer(self):
        api = AgentFramework(self.factory, max_concurrency=1)
        agent = api.get_agent("test", self.owner)
        run = await agent.execute("slow", self.owner)
        await asyncio.sleep(0)
        self.release.set()
        self.advance(11)
        async with asyncio.timeout(2):
            final = await api.wait(run.id, self.owner)
        self.assertEqual(final.status, RunStatus.TIMEOUT)
        self.assertEqual([e.kind for e in final.events], ["pending", "started", "timeout"])
        self.assertEqual(await api.cancel(run.id, self.owner), final)

    async def test_overdue_startup_never_calls_runtime(self):
        self.release.set()
        api = AgentFramework(self.factory)
        agent = api.get_agent("test", self.owner)
        for target, method in ((api._store, "start"), (self.factory.authorization, "authorize")):
            with self.subTest(method=method):
                original = getattr(target, method)

                def delayed(*args, original=original):
                    result = original(*args)
                    self.advance(11)
                    return result

                run = await agent.execute(method, self.owner)
                with patch.object(target, method, side_effect=delayed):
                    await asyncio.sleep(0)
                async with asyncio.timeout(2):
                    final = await api.wait(run.id, self.owner)
                self.assertEqual(final.status, RunStatus.TIMEOUT)
                self.assertEqual([e.kind for e in final.events], ["pending", "started", "timeout"])
                self.assertNotIn(method, self.calls)

    async def test_overdue_failure_cannot_beat_a_delayed_timer(self):
        async def respond(message, emit):
            self.advance(11)
            raise RuntimeError("private")

        self.respond = respond
        api = AgentFramework(self.factory)
        agent = api.get_agent("test", self.owner)
        run = await agent.execute("slow", self.owner)
        await asyncio.sleep(0)
        async with asyncio.timeout(2):
            final = await api.wait(run.id, self.owner)
        self.assertEqual(final.status, RunStatus.TIMEOUT)
        self.assertEqual([e.kind for e in final.events], ["pending", "started", "timeout"])
        self.assertEqual(self.calls, ["slow"])

    async def test_queued_cancellation_and_failure_do_not_stall_later_runs(self):
        async def respond(message, emit):
            if message == "fail":
                await self.release.wait()
                asyncio.get_running_loop().call_soon(emit, Event("message", "late"))
                raise RuntimeError("private")
            return Result(message)

        self.respond = respond
        api = AgentFramework(self.factory, max_concurrency=1, max_queue=1)
        agent = api.get_agent("test", self.owner)
        first = await agent.execute("fail", self.owner)
        queued = await agent.execute("queued", self.owner)
        await asyncio.sleep(0)
        self.assertEqual(api.get_run(first.id, self.owner).status, RunStatus.RUNNING)
        final = await api.cancel(queued.id, self.owner)
        self.assertEqual(final.status, RunStatus.CANCELLED)
        successor = await agent.execute("next", self.owner)
        self.release.set()
        async with asyncio.timeout(2):
            self.assertEqual((await api.wait(successor.id, self.owner)).output, "next")
        failed = await api.wait(first.id, self.owner)
        self.assertEqual([e.kind for e in failed.events], ["pending", "started", "failed"])
        self.assertEqual(await api.wait(queued.id, self.owner), final)
        self.assertEqual(self.calls, ["fail", "next"])
