import asyncio
import unittest
from unittest.mock import patch

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.agents import DraftAgent
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.submission import CapacityExceeded
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPause, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_revoked_queued_request_never_calls_engine(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource(), max_concurrency=1)
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        tester = login(app, "tester")
        entry = app.get_draft_agent(draft, tester)
        other = login(app, "user")
        app.grants.grant(
            login(app, "admin"),
            draft.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        blocker = app.get_draft_agent(draft, other)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        pause = SimulationPause()
        engine.enqueue(SimulationPlan(pause=pause))
        running = await blocker.execute("占用名额", login(app, "user"))
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            caller = login(app, "tester")
            queued = await entry.execute("排队请求", caller)
            await asyncio.sleep(0)
            self.assertEqual(app.get_run(queued.id, tester).status, "PENDING")
            app.grants.revoke(
                login(app, "admin"), entry.agent_id, tester.principal_kind, tester.principal_id
            )
            with self.assertRaises(PermissionError):
                await entry.execute("撤权后提交", login(app, "tester"))
            with self.assertRaises(PermissionError):
                app.history.list_messages(queued.session_id, tester)
        finally:
            pause.release.set()
        self.assertEqual((await app.wait(running.id, other)).status, "COMPLETED")
        async with asyncio.timeout(2):
            kinds = [e.kind async for e in app.events(queued.id, login(app, "admin"))]
        self.assertEqual(kinds, ["PENDING", "RUNNING", "FAILED"])
        self.assertEqual(engine.call_count, 1)
        logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertTrue(any(e.run_id == queued.id and e.decision == "deny" for e in logs))
        self.assertEqual(
            app.get_run(queued.id, login(app, "admin")).error_code, "permission_denied"
        )
        after = await blocker.execute("撤权后继续调试", login(app, "user"))
        self.assertEqual((await app.wait(after.id, login(app, "user"))).status, "COMPLETED")
        self.assertEqual(engine.call_count, 2)

    def queue(
        self, *, concurrency: int = 1, history: bool = False
    ) -> tuple[Application[object], DraftAgent, SimulatedRuntime]:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
            max_concurrency=concurrency,
            pending_capacity=1,
            retain_native_history=history,
            queue_timeout=10,
        )
        self.addCleanup(app.close)
        entry = app.get_draft_agent(configure_agent(app, "simulated", CONFIG), login(app, "tester"))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        return app, entry, engine

    async def advance_past_deadline(self) -> None:
        # 先让调度任务开始等名额，再推进事件循环的时钟，保留实际时间的流逝。
        await asyncio.sleep(0)
        loop = asyncio.get_running_loop()
        now = loop.time
        with patch.object(loop, "slow_callback_duration", loop.slow_callback_duration + 11):
            self.enterContext(patch.object(loop, "time", lambda: now() + 11))
            await asyncio.sleep(0)

    async def test_burst_can_fill_all_running_and_waiting_places_before_dispatch(self) -> None:
        app, entry, engine = self.queue(concurrency=2)
        pauses = (SimulationPause(), SimulationPause())
        for pause in pauses:
            engine.enqueue(SimulationPlan(pause=pause))
        try:
            handles = [await entry.execute("材料", login(app, "tester")) for _ in range(3)]
            with self.assertRaises(CapacityExceeded):
                await entry.execute("满载", login(app, "tester"))
            for pause in pauses:
                await asyncio.wait_for(pause.reached.wait(), timeout=1)
            self.assertEqual(engine.call_count, 2)
            self.assertEqual(app.get_run(handles[2].id, login(app, "tester")).status, "PENDING")
        finally:
            for pause in pauses:
                pause.release.set()
        for handle in handles:
            self.assertEqual((await app.wait(handle.id, login(app, "tester"))).status, "COMPLETED")

    def test_queue_timeout_requires_finite_positive_seconds(self) -> None:
        for timeout in (False, True, 0, -1, float("inf"), float("nan")):
            with self.subTest(timeout=timeout), self.assertRaisesRegex(ValueError, "排队超时"):
                start(StorageBackend.MEMORY, queue_timeout=timeout).close()

    async def test_full_queue_rejects_then_timeout_frees_capacity_without_starting(self) -> None:
        app, entry, engine = self.queue()
        pause = SimulationPause()
        engine.enqueue(SimulationPlan(pause=pause))
        running = await entry.execute("占用名额", login(app, "tester"))
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            queued = await entry.execute("等待名额", login(app, "tester"))
            rejected = login(app, "tester")
            with self.assertRaises(CapacityExceeded):
                await entry.execute("满载", rejected)
            logs = app.storage.query_audit(login(app, "auditor"), request_id=rejected.request_id)
            self.assertEqual(
                [(e.action, e.reason_code, e.run_id) for e in logs if e.result == "failure"],
                [("run.submit", "capacity_exceeded", None)],
            )
            with app.storage.transaction() as tx:
                self.assertEqual([r.run_id for r in tx.runs.list_runs()], [running.id, queued.id])

            await self.advance_past_deadline()
            result = await asyncio.wait_for(app.wait(queued.id, login(app, "tester")), timeout=2)
            self.assertEqual(result, app.get_run(queued.id, login(app, "tester")))
            self.assertEqual((result.status, result.error_code), ("TIMEOUT", "queue_timeout"))
            self.assertIsNone(result.started_at)
            self.assertIsNotNone(result.ended_at)
            self.assertIsNone(result.reply)
            self.assertEqual(engine.call_count, 1)
            self.assertEqual(app.get_run(running.id, login(app, "tester")).status, "RUNNING")
            replacement = await entry.execute("重新排队", login(app, "tester"))
        finally:
            pause.release.set()
        for handle in (running, replacement):
            self.assertEqual((await app.wait(handle.id, login(app, "tester"))).status, "COMPLETED")
        self.assertEqual(engine.call_count, 2)
        self.assertEqual(
            [event.kind async for event in app.events(queued.id, login(app, "tester"))],
            ["PENDING", "TIMEOUT"],
        )

    async def test_timed_out_follow_up_keeps_original_history_for_retry(self) -> None:
        app, entry, engine = self.queue(history=True)
        first = await entry.execute("首问", login(app, "tester"))
        self.assertEqual((await app.wait(first.id, login(app, "tester"))).status, "COMPLETED")
        with app.storage.transaction() as tx:
            original = tx.sessions.get_recovery_mapping(first.session_id)
            self.assertIsNotNone(original)

        pause = SimulationPause()
        engine.enqueue(SimulationPlan(pause=pause, failure="模拟失败"))
        blocking = await entry.execute("独立会话", login(app, "tester"))
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            follow = app.get_session_agent(first.session_id, login(app, "tester"))
            caller = login(app, "tester")
            queued = await follow.resume(first.session_id, "追问", caller)
            await self.advance_past_deadline()
            async with asyncio.timeout(2):
                kinds = [e.kind async for e in app.events(queued.id, login(app, "tester"))]
            self.assertEqual(kinds, ["PENDING", "TIMEOUT"])
            logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
            self.assertEqual(
                [(e.run_id, e.reason_code) for e in logs if e.result == "failure"],
                [(queued.id, "queue_timeout")],
            )
            with app.storage.transaction() as tx:
                self.assertEqual(tx.sessions.get_recovery_mapping(first.session_id), original)
            retry = await follow.resume(first.session_id, "重新追问", login(app, "tester"))
            await asyncio.sleep(0)
            self.assertEqual(app.get_run(retry.id, login(app, "tester")).status, "PENDING")
            self.assertEqual(engine.call_count, 2)
        finally:
            pause.release.set()
        self.assertEqual((await app.wait(blocking.id, login(app, "tester"))).status, "FAILED")
        self.assertEqual((await app.wait(retry.id, login(app, "tester"))).status, "COMPLETED")
        self.assertEqual(engine.call_count, 3)
        self.assertEqual(app.get_run(queued.id, login(app, "tester")).status, "TIMEOUT")
