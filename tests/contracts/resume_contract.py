import asyncio
from dataclasses import replace

from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.execution.submission import RunHandle
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable
from agent_foundry.framework.interfaces.submission import Run, RunEvent, SessionConflict
from agent_foundry.runtimes.simulated import SimulationPause, SimulationPlan
from tests.contracts.audit_contract import context
from tests.contracts.execution_contract import TurnLifecycle


class ResumeContract(TurnLifecycle):
    async def asyncSetUp(self) -> None:
        first = await self.entry.execute("材料", self.user)
        self.assertEqual((await self.app.wait(first.id, self.user)).status, "COMPLETED")
        self.sid = first.session_id
        with self.app.storage.transaction() as tx:
            mapping = tx.sessions.get_recovery_mapping(self.sid)
            assert mapping is not None
            self.mapping = mapping
            (self.session,) = tx.sessions.list_sessions()
            (self.original_run,) = tx.runs.list_runs()
            self.messages = tx.sessions.list_messages()
            self.events = tx.runs.list_events()
        self.follow = self.app.get_session_agent(self.sid, self.user)

    async def submit(self, message: str, user: CallContext) -> RunHandle:
        return await self.follow.resume(self.sid, message, user)

    async def test_each_write_fault_preserves_mapping_and_allows_retry(self) -> None:
        for fault in ("append_message", "append_event", "commit"):
            with self.subTest(fault=fault):
                await self.assert_rollback(self.submit, fault)
                with self.app.storage.transaction() as tx:
                    self.assertEqual(tx.sessions.get_recovery_mapping(self.sid), self.mapping)
        handle = await self.submit("再试", context("debug"))
        self.assertEqual((await self.app.wait(handle.id, self.user)).status, "COMPLETED")
        self.assertEqual(self.runtime.call_count, 2)

    async def test_claim_requires_a_run_and_first_event_in_the_same_transaction(self) -> None:
        with self.assertRaises(ValueError), self.app.storage.transaction() as tx:
            tx.sessions.claim_session(self.mapping, "next")
        with self.app.storage.transaction() as tx:
            self.assertEqual(tx.sessions.get_session(self.sid), self.session)
            tx.sessions.claim_session(self.mapping, "next")
            self.assertEqual(
                tx.sessions.get_session(self.sid), replace(self.session, active_run_id="next")
            )
            tx.runs.insert_run(
                Run(
                    "next",
                    self.sid,
                    "req",
                    self.original_run.queued_at,
                    self.original_run.engine,
                    self.original_run.model,
                ),
                1,
                self.user,
            )
            tx.runs.append_event(RunEvent("next", 1, self.original_run.queued_at))
        with self.app.storage.transaction() as tx:
            self.assertEqual(tx.sessions.get_recovery_mapping(self.sid), self.mapping)
            self.assertEqual(len(tx.runs.list_runs()), 2)
            self.assertEqual(tx.sessions.list_messages(), self.messages)

    async def test_engine_failure_releases_without_confirming_uncertain_history(self) -> None:
        self.runtime.enqueue(SimulationPlan(failure="合成故障"))
        handle = await self.submit("后续", context("debug"))
        result = await self.app.wait(handle.id, self.user)
        self.assertEqual(result, self.app.get_run(handle.id, self.user))
        self.assertEqual(
            (result.status, result.reply, result.error_code), ("FAILED", None, "engine_failure")
        )
        with self.app.storage.transaction() as tx:
            self.assertEqual(tx.sessions.list_sessions(), (self.session,))
            self.assertEqual(tx.sessions.list_messages()[:-1], self.messages)
            self.assertEqual(tx.sessions.list_messages()[-1].role, "user")
            self.assertEqual(tx.runs.list_events()[: len(self.events)], self.events)
            self.assertEqual(
                [e.kind for e in tx.runs.list_events()[len(self.events) :]],
                ["PENDING", "RUNNING", "DELTA", "DELTA", "FAILED"],
            )
            self.assertIsNone(tx.sessions.get_recovery_mapping(self.sid))
        audit = self.app.storage.query_audit(context("audit.read"))
        self.assertEqual(
            [e.reason_code for e in audit if e.run_id == handle.id and e.result == "failure"],
            ["engine_failure"],
        )
        before = self.snapshot()
        with self.assertRaises(NativeHistoryUnavailable):
            await self.submit("再次追问", context("debug"))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.runtime.call_count, 2)

    async def test_resume_rechecks_history_and_blocks_session_or_purpose_changes(self) -> None:
        before = self.snapshot()
        with self.assertRaises(ValueError):
            await self.follow.resume("another", "追问", self.user)
        with self.assertRaises(ValueError):
            await replace(self.follow, version=1).resume(self.sid, "追问", self.user)
        self.assertFalse(hasattr(self.follow, "execute"))
        self.runtime.set_native_history(self.sid, self.mapping.native_session_id, available=False)
        user = context("debug")
        with self.assertRaises(NativeHistoryUnavailable):
            await self.submit("追问", user)
        self.assert_failure(user, "history_unavailable")
        self.assertEqual(self.snapshot(), before)

    async def test_borrowed_entry_and_session_id_require_original_owner_and_current_grant(
        self,
    ) -> None:
        before = self.snapshot()
        for caller in (replace(context("debug"), principal_id="other"), context("debug", "team-b")):
            self.app.grants.grant(
                context("grant.manage", caller.scope),
                self.draft.agent_id,
                caller.principal_kind,
                caller.principal_id,
                frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
            )
            with self.assertRaises(PermissionError):
                self.app.get_session_agent(self.sid, caller)
            with self.assertRaises(PermissionError):
                await self.submit("试图借用", caller)
            audit = self.app.storage.query_audit(
                context("audit.read", caller.scope), request_id=caller.request_id
            )
            self.assertEqual(
                [(e.action, e.decision) for e in audit],
                [("session.get", "deny"), ("run.submit", "deny")],
            )
            self.assertEqual(self.snapshot(), before)
        self.app.grants.revoke(
            context("grant.manage"),
            self.draft.agent_id,
            self.user.principal_kind,
            self.user.principal_id,
        )
        with self.assertRaises(PermissionError):
            await self.submit("撤销后追问", self.user)
        self.assertEqual(self.snapshot(), before)
        self.app.grants.grant(
            context("grant.manage"),
            self.draft.agent_id,
            self.user.principal_kind,
            self.user.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        handle = await self.submit("允许", context("debug"))
        self.assertEqual((await self.app.wait(handle.id, self.user)).status, "COMPLETED")
        self.assertEqual(self.runtime.call_count, 2)

    async def test_occupied_session_rejects_concurrent_resume_and_recovers_on_release(self) -> None:
        pause = SimulationPause()
        self.runtime.enqueue(SimulationPlan(pause=pause))
        try:
            handle = await self.submit("占用", context("debug"))
            with self.app.storage.transaction() as tx:
                self.assertEqual(tx.sessions.get_recovery_mapping(self.sid), self.mapping)
            with self.assertRaises(SessionConflict):
                await self.submit("抢占", context("debug"))
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            with self.app.storage.transaction() as tx:
                self.assertIsNone(tx.sessions.get_recovery_mapping(self.sid))
            with self.assertRaises(SessionConflict):
                await self.submit("抢占", context("debug"))
            self.assertEqual(len(self.snapshot().runs), 2)
        finally:
            pause.release.set()
        await self.app.wait(handle.id, self.user)
        again = await self.submit("再次追问", context("debug"))
        self.assertEqual((await self.app.wait(again.id, self.user)).status, "COMPLETED")
        self.assertEqual(self.runtime.call_count, 3)
