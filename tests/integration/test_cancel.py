import asyncio
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable
from agent_foundry.framework.interfaces.submission import CapacityExceeded, SessionConflict
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPause, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, WEB_TESTER, configure_agent, login


class CancelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
            retain_messages=True,
            retain_native_history=True,
            pending_capacity=1,
            queue_timeout=20,
            run_timeout=30,
        )
        self.addCleanup(self.app.close)
        draft = configure_agent(self.app, "simulated", CONFIG)
        self.entry = self.app.get_draft_agent(draft, login(self.app, "tester"))
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.engine = engine

    def advance(self, seconds: int) -> None:
        loop = asyncio.get_running_loop()
        now = loop.time
        self.enterContext(patch.object(loop, "slow_callback_duration", 120))
        self.enterContext(patch.object(loop, "time", lambda: now() + seconds))

    async def test_cancel_queued_follow_up_releases_place_and_keeps_history(self) -> None:
        await self.check_queued_stop("CANCELLED")

    async def test_queue_timeout_releases_place_and_keeps_history(self) -> None:
        await self.check_queued_stop("TIMEOUT")

    async def check_queued_stop(self, expected: str) -> None:
        app = self.app
        for failure in (None, "迟到失败"):
            with self.subTest(failure=failure):
                first = await self.entry.execute("首问", login(app, "tester"))
                await app.wait(first.id, login(app, "tester"))
                follow = app.get_session_agent(first.session_id, login(app, "tester"))
                pause = SimulationPause()
                self.engine.enqueue(SimulationPlan(pause=pause))
                blocker = await self.entry.execute("独立会话", login(app, "tester"))
                try:
                    await asyncio.wait_for(pause.reached.wait(), 1)
                    calls = self.engine.call_count
                    # 迟到的名额不能让已结束的追问消耗下一次成功或失败的引擎计划。
                    self.engine.enqueue(SimulationPlan(reply="仅重试可见", failure=failure))
                    queued = await follow.resume(first.session_id, "排队", login(app, "tester"))
                    await asyncio.sleep(0)
                    self.assertEqual(app.get_run(queued.id, login(app, "tester")).status, "PENDING")
                    if expected == "TIMEOUT":
                        self.advance(21)
                    else:
                        actor = login(app, "tester")
                        self.assertTrue(await app.cancel(queued.id, actor))
                        logs = app.storage.query_audit(
                            login(app, "auditor"), request_id=actor.request_id
                        )
                        self.assertEqual(
                            [(e.action, e.run_id, e.result) for e in logs if e.result],
                            [("run.cancel", queued.id, "success")],
                        )
                    result = await asyncio.wait_for(app.wait(queued.id, login(app, "tester")), 1)
                    self.assertEqual(result.status, expected)
                    self.assertFalse(await app.cancel(queued.id, login(app, "tester")))
                    self.assertIsNone(result.started_at)
                    retry = await follow.resume(first.session_id, "重试", login(app, "tester"))
                    self.assertEqual(self.engine.call_count, calls)
                finally:
                    pause.release.set()
                self.assertEqual(
                    (await app.wait(blocker.id, login(app, "tester"))).status,
                    "COMPLETED",
                )
                retried = await app.wait(retry.id, login(app, "tester"))
                self.assertEqual(retried.status, "FAILED" if failure else "COMPLETED")
                self.assertEqual(retried.reply, None if failure else "仅重试可见")
                self.assertEqual(app.get_run(queued.id, login(app, "tester")), result)
                self.assertIsNone(result.reply)
                self.assertEqual(self.engine.call_count, calls + 1)
                self.assertFalse(await app.cancel(queued.id, login(app, "tester")))
                await self.assert_events(queued.id, ["PENDING", expected])

    async def assert_events(self, run_id: str, expected: list[str]) -> None:
        app = self.app
        self.assertEqual([e.kind async for e in app.events(run_id, login(app, "tester"))], expected)
        tail = app.events(run_id, login(app, "tester"), after_sequence=len(expected))
        self.assertEqual([e async for e in tail], [])

    async def test_running_cancel_holds_session_and_slot_until_late_result(self) -> None:
        for actor, failure in (("tester", None), ("admin", "迟到失败")):
            with self.subTest(actor=actor, failure=failure):
                await self.check_running_stop(actor, failure)

    async def test_running_timeout_holds_session_and_slot_until_late_result(self) -> None:
        for failure in (None, "迟到失败"):
            with self.subTest(failure=failure):
                await self.check_running_stop(None, failure)

    async def check_running_stop(self, actor: str | None, failure: str | None) -> None:
        app = self.app
        first = await self.entry.execute("首问", login(app, "tester"))
        await app.wait(first.id, login(app, "tester"))
        follow = app.get_session_agent(first.session_id, login(app, "tester"))
        pause = SimulationPause(ignore_cancellation=True)
        self.engine.enqueue(SimulationPlan(pause=pause, pause_after_events=1, failure=failure))
        handle = await follow.resume(first.session_id, "追问", login(app, "tester"))
        try:
            await asyncio.wait_for(pause.reached.wait(), 1)
            calls = self.engine.call_count
            if actor is None:
                self.advance(31)
            else:
                caller = login(app, actor)
                self.assertTrue(await app.cancel(handle.id, caller))
                audit = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
                self.assertEqual(
                    [
                        (e.principal_id, e.session_id, e.run_id)
                        for e in audit
                        if e.result == "success"
                    ],
                    [(actor, first.session_id, handle.id)],
                )
            result = await asyncio.wait_for(app.wait(handle.id, login(app, "tester")), 1)
            expected = "TIMEOUT" if actor is None else "CANCELLED"
            self.assertEqual(result.status, expected)
            if actor is None:
                self.assertEqual(result.error_code, "run_timeout")
            other = await self.entry.execute("其他会话", login(app, "tester"))
            await asyncio.sleep(0)
            self.assertIsNone(result.reply)
            self.assertFalse(await app.cancel(handle.id, login(app, "tester")))
            with self.assertRaises(SessionConflict):
                app.get_session_agent(first.session_id, login(app, "tester"))
            with self.assertRaises(CapacityExceeded):
                await self.entry.execute("仍满载", login(app, "tester"))
            self.assertEqual(app.get_run(other.id, login(app, "tester")).status, "PENDING")
            self.assertEqual(self.engine.call_count, calls)
        finally:
            pause.release.set()
        self.assertEqual((await app.wait(other.id, login(app, "tester"))).status, "COMPLETED")
        self.assertEqual(app.get_run(handle.id, login(app, "tester")), result)
        self.assertEqual(app.get_run(first.id, login(app, "tester")).reply, "合成回复")
        self.assertFalse(await app.cancel(handle.id, login(app, "tester")))
        await self.assert_events(handle.id, ["PENDING", "RUNNING", "DELTA", expected])
        with self.assertRaises(NativeHistoryUnavailable):
            app.get_session_agent(first.session_id, login(app, "tester"))

    async def test_cancel_requires_current_debug_grant_and_session_ownership(self) -> None:
        app = self.app
        owner = login(app, WEB_TESTER)
        pause = SimulationPause()
        self.engine.enqueue(SimulationPlan(pause=pause))
        handle = await self.entry.execute("材料", owner)
        try:
            await asyncio.wait_for(pause.reached.wait(), 1)
            user = login(app, "user")
            app.grants.grant(
                login(app, "admin"),
                self.entry.agent_id,
                user.principal_kind,
                user.principal_id,
                frozenset({AgentAction.DEBUG}),
            )
            for caller in (login(app, "user"), login(app, "auditor")):
                with self.assertRaises(PermissionError):
                    await app.cancel(handle.id, caller)
                logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
                self.assertEqual(
                    [(e.action, e.decision, e.run_id) for e in logs],
                    [("run.cancel", "deny", handle.id)],
                )
                self.assertEqual(app.get_run(handle.id, owner).status, "RUNNING")
            self.assertEqual(self.engine.call_count, 1)
            self.assertTrue(await app.cancel(handle.id, login(app, FEISHU_TESTER)))
            other = await self.entry.execute("其他会话", login(app, "tester"))
            async with asyncio.timeout(1):
                self.assertEqual((await app.wait(other.id, owner)).status, "COMPLETED")
        finally:
            pause.release.set()

    async def test_cancel_after_completion_cannot_claim_a_successful_cancellation(self) -> None:
        app = self.app
        first = await self.entry.execute("材料", login(app, "tester"))
        result = await app.wait(first.id, login(app, "tester"))
        caller = login(app, "tester")
        self.assertFalse(await app.cancel(first.id, caller))
        self.assertEqual(app.get_run(first.id, login(app, "tester")), result)
        logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual(
            [(e.result, e.reason_code) for e in logs if e.result], [("failure", "conflict")]
        )

    async def test_expired_deadline_wins_when_result_becomes_ready_in_same_tick(self) -> None:
        app = self.app
        for failure in (None, "迟到失败"):
            with self.subTest(failure=failure):
                pause = SimulationPause()
                self.engine.enqueue(SimulationPlan(pause=pause, failure=failure))
                handle = await self.entry.execute("材料", login(app, "tester"))
                await asyncio.wait_for(pause.reached.wait(), 1)
                pause.release.set()
                self.advance(31)
                result = await asyncio.wait_for(app.wait(handle.id, login(app, "tester")), 1)
                self.assertEqual(result.error_code, "run_timeout")
                self.assertIsNone(result.reply)
                await self.assert_events(handle.id, ["PENDING", "RUNNING", "TIMEOUT"])

    async def test_revocation_blocks_cancel_even_if_history_access_restored(self) -> None:
        app = self.app
        owner = login(app, "tester")
        pause = SimulationPause()
        self.engine.enqueue(SimulationPlan(pause=pause))
        handle = await self.entry.execute("材料", owner)
        try:
            await asyncio.wait_for(pause.reached.wait(), 1)
            app.grants.revoke(
                login(app, "admin"), self.entry.agent_id, owner.principal_kind, owner.principal_id
            )
            app.grants.grant(
                login(app, "admin"),
                self.entry.agent_id,
                owner.principal_kind,
                owner.principal_id,
                frozenset({AgentAction.READ_OWN_HISTORY}),
            )
            with self.assertRaises(PermissionError):
                await app.cancel(handle.id, login(app, "tester"))
        finally:
            pause.release.set()
        self.assertEqual((await app.wait(handle.id, login(app, "admin"))).status, "COMPLETED")
        with self.assertRaises(PermissionError):
            await app.cancel(handle.id, login(app, "tester"))

    async def test_workspace_cleanup_still_owns_the_cancelled_session(self) -> None:
        app = self.app
        pause = SimulationPause()
        self.engine.enqueue(SimulationPlan(pause=pause))
        cleanup = TemporaryDirectory.cleanup
        observed: list[str | None] = []
        cleaned = asyncio.Event()

        def observe(directory: TemporaryDirectory[str]) -> None:
            with app.storage.transaction() as tx:
                session = tx.sessions.get_session(handle.session_id)
                assert session is not None
                self.assertEqual(session.principal_id, "tester")
                observed.append(session.active_run_id)
            cleanup(directory)
            cleaned.set()

        with patch.object(TemporaryDirectory, "cleanup", observe):
            handle = await self.entry.execute("材料", login(app, "tester"))
            try:
                await asyncio.wait_for(pause.reached.wait(), 1)
                await app.cancel(handle.id, login(app, "admin"))
                await asyncio.wait_for(cleaned.wait(), 1)
            finally:
                pause.release.set()
        self.assertEqual(observed, [handle.id])
