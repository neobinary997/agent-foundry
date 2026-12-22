import asyncio
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.execution.submission import QueueClosed
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPause, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_wait_and_event_subscribers_can_read_the_committed_cancellation(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        pause = SimulationPause()
        engine.enqueue(SimulationPlan(pause=pause))
        handle = await entry.execute("材料", login(app, "tester"))
        await asyncio.wait_for(pause.reached.wait(), 1)

        async def watch() -> list[str]:
            return [e.kind async for e in app.events(handle.id, login(app, "tester"))]

        waiter = asyncio.create_task(app.wait(handle.id, login(app, "tester")))
        stream = asyncio.create_task(watch())
        await asyncio.sleep(0)
        await asyncio.wait_for(app.aclose(), 1)
        result, events = await asyncio.gather(waiter, stream)
        self.assertEqual(result.status, "CANCELLED")
        self.assertEqual(events, ["PENDING", "RUNNING", "CANCELLED"])

    async def test_aclose_reports_cleanup_failure_and_still_closes_storage(self) -> None:
        await self.check_cleanup_failure(cancel_first=False)

    async def test_aclose_reports_cleanup_failure_after_explicit_cancellation(self) -> None:
        await self.check_cleanup_failure(cancel_first=True)

    async def check_cleanup_failure(self, *, cancel_first: bool) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        pause = SimulationPause(ignore_cancellation=True)
        engine.enqueue(SimulationPlan(pause=pause))
        cleanup = TemporaryDirectory.cleanup

        def fail(directory: TemporaryDirectory[str]) -> None:
            cleanup(directory)
            raise OSError("工作目录清理失败")

        with patch.object(TemporaryDirectory, "cleanup", fail):
            handle = await entry.execute("材料", login(app, "tester"))
            await asyncio.wait_for(pause.reached.wait(), 1)
            if cancel_first:
                self.assertTrue(await app.cancel(handle.id, login(app, "tester")))
            app.close()
            pause.release.set()
            with (
                self.assertLogs("agent_foundry.framework.execution.submission", level="ERROR"),
                self.assertRaisesRegex(OSError, "工作目录清理失败"),
            ):
                await asyncio.wait_for(app.aclose(), 1)
        with self.assertRaisesRegex(RuntimeError, "已关闭"), app.storage.transaction():
            self.fail("关闭后仍能访问存储")

    async def test_close_waits_for_engine_cleanup_before_releasing_storage(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "shutdown.sqlite"
        app = start(
            StorageBackend.SQLITE,
            sqlite_path=path,
            identity_source=MockIdentitySource(),
            retain_messages=True,
        )
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        pause = SimulationPause(ignore_cancellation=True)
        engine.enqueue(SimulationPlan(pause=pause, reply="迟到回复"))
        engine.set_native_history("probe", "synthetic", True)
        running = await entry.execute("运行", login(app, "tester"))
        try:
            await asyncio.wait_for(pause.reached.wait(), 1)
            queued = await entry.execute("排队", login(app, "tester"))
            app.close()
            with self.assertRaises(QueueClosed):
                await entry.execute("关闭后提交", login(app, "tester"))
            closing_task = asyncio.create_task(app.aclose())
            await asyncio.sleep(0)
            self.assertFalse(closing_task.done())
            self.assertTrue(await engine.has_native_history("probe", "synthetic"))
            (active,) = [
                s
                for s in app.history.list_sessions(login(app, "tester")).sessions
                if s.session_id == running.session_id
            ]
            self.assertEqual(active.active_run_id, running.id)
        finally:
            pause.release.set()
        await asyncio.wait_for(closing_task, 1)
        self.assertEqual(engine.call_count, 1)
        self.assertFalse(await engine.has_native_history("probe", "synthetic"))
        with self.assertRaisesRegex(RuntimeError, "已关闭"), app.storage.transaction():
            self.fail("关闭后仍能访问存储")
        with closing(
            start(StorageBackend.SQLITE, sqlite_path=path, identity_source=MockIdentitySource())
        ) as reopened:
            for handle, expected in (
                (queued, ["PENDING", "CANCELLED"]),
                (running, ["PENDING", "RUNNING", "CANCELLED"]),
            ):
                result = reopened.get_run(handle.id, login(reopened, "tester"))
                self.assertEqual((result.status, result.reply), ("CANCELLED", None))
                events = reopened.history.list_events(handle.id, login(reopened, "tester"))
                self.assertEqual([e.kind for e in events], expected)
            sessions = reopened.history.list_sessions(login(reopened, "tester")).sessions
            self.assertEqual([s.active_run_id for s in sessions], [None, None])
            audit = reopened.storage.query_audit(login(reopened, "auditor"))
            self.assertCountEqual(
                [
                    e.run_id
                    for e in audit
                    if e.action == "run.execute" and e.reason_code == "cancelled"
                ],
                [queued.id, running.id],
            )
