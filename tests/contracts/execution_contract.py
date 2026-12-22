import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.execution.submission import RunHandle, RunInterrupted
from agent_foundry.framework.interfaces.runtime import (
    ModelCallResult,
    ModelUsage,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.framework.interfaces.submission import SessionConflict
from agent_foundry.runtimes.simulated import SimulationPause, SimulationPlan
from tests.contracts.audit_contract import context
from tests.contracts.submission_contract import SubmissionFixture


class TurnLifecycle(SubmissionFixture):
    retain_native_history = True

    async def submit(self, message: str, user: CallContext) -> RunHandle:
        return await self.entry.execute(message, user)

    async def test_start_commit_rollback_keeps_pending_only(self) -> None:
        await self.check_commit_fault("RUNNING", ["PENDING"], 0)

    async def test_terminal_commit_rollback_never_delivers_success(self) -> None:
        usage = ModelUsage(UsageSource.PROVIDER, UsageGranularity.TURN, 1, 2)
        call = ModelCallResult(UsageGranularity.TURN, usage=usage)
        self.runtime.enqueue(SimulationPlan(model_calls=(call,)))
        await self.check_commit_fault("COMPLETED", ["PENDING", "RUNNING", "DELTA", "DELTA"], 1)

    async def test_completed_turn_cannot_accept_a_late_user_message(self) -> None:
        handle = await self.submit("材料", self.user)
        await self.app.wait(handle.id, self.user)
        before = self.snapshot()
        user, reply = before.messages[-2:]
        late = replace(user, message_id="late", sequence=reply.sequence + 1)
        with self.assertRaises(ValueError), self.app.storage.transaction() as tx:
            tx.sessions.append_message(late)
        self.assertEqual(self.snapshot(), before)

    async def check_commit_fault(self, kind: str, expected: list[str], calls: int) -> None:
        transaction = self.app.storage.transaction
        staged = []
        original = self.snapshot()
        mapping = None
        if original.sessions:
            with transaction() as tx:
                mapping = tx.sessions.get_recovery_mapping(original.sessions[0].session_id)
                self.assertIsNotNone(mapping)

        @contextmanager
        def fail_commit() -> Iterator[Transaction]:
            with transaction() as tx:
                before = tx.runs.list_events()
                yield tx
                after = tx.runs.list_events()
                if after != before and after[-1].kind == kind:
                    session = tx.sessions.list_sessions()[0]
                    staged.append(
                        (
                            tx.runs.list_runs()[-1].status,
                            len(tx.sessions.list_messages()),
                            tx.sessions.get_recovery_mapping(session.session_id) is not None,
                            len(tx.runs.list_usage(after[-1].run_id)),
                        )
                    )
                    raise OSError("提交故障")

        with patch.object(self.app.storage, "transaction", fail_commit):
            handle = await self.submit("材料", context("debug"))
            with self.assertRaises(RunInterrupted):
                await asyncio.wait_for(self.app.wait(handle.id, self.user), timeout=1)
        self.assertEqual(staged, [(kind, len(original.messages) + 1 + calls, bool(calls), calls)])
        self.assertEqual(self.runtime.call_count - original.calls, calls)
        result = self.app.get_run(handle.id, self.user)
        self.assertEqual(result.status, "PENDING" if kind == "RUNNING" else "RUNNING")
        self.assertIsNone(result.reply)
        delivered = []
        async with asyncio.timeout(1):
            with self.assertRaises(RunInterrupted):
                async for event in self.app.events(handle.id, self.user):
                    delivered.append(event.kind)
        self.assertEqual(delivered, expected)
        with transaction() as tx:
            self.assertEqual(tx.runs.list_usage(handle.id), ())
            self.assertEqual(tx.runs.list_runs()[:-1], original.runs)
            self.assertEqual(tx.runs.list_events()[: len(original.events)], original.events)
            self.assertEqual(
                [e.kind for e in tx.runs.list_events() if e.run_id == handle.id], expected
            )
            self.assertEqual(tx.sessions.list_messages()[:-1], original.messages)
            self.assertEqual(tx.sessions.list_messages()[-1].run_id, handle.id)
            self.assertEqual(
                tx.sessions.get_recovery_mapping(handle.session_id),
                mapping if kind == "RUNNING" else None,
            )
            self.assertEqual(tx.sessions.list_sessions()[0].active_run_id, handle.id)
        if original.sessions:
            committed = self.snapshot()
            with self.assertRaises(SessionConflict):
                await self.submit("追问", context("debug"))
            self.assertEqual(self.snapshot(), committed)
        audit = self.app.storage.query_audit(context("audit.read"))
        self.assertFalse(
            any(
                e.action == "run.wait" and e.result == "success" and e.run_id == handle.id
                for e in audit
            )
        )
        self.assertTrue(
            any(
                e.action == "run.execute"
                and e.run_id == handle.id
                and e.reason_code == "storage_failure"
                for e in audit
            )
        )


class ExecutionContract(TurnLifecycle):
    async def test_history_is_isolated_even_with_a_grant_in_another_scope(self) -> None:
        handle = await self.submit("原范围", self.user)
        await self.app.wait(handle.id, self.user)
        other = context("debug", "team-b")
        self.app.grants.grant(
            context("grant.manage", other.scope),
            self.draft.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.READ_OWN_HISTORY}),
        )
        history = self.app.history
        self.assertEqual(history.list_sessions(other).sessions, ())
        with self.assertRaises(PermissionError):
            history.list_messages(handle.session_id, other)
        with self.assertRaises(PermissionError):
            history.list_events(handle.id, other)
        self.assertEqual(history.list_messages(handle.session_id, self.user)[0].body, "原范围")
        self.assertEqual(history.list_events(handle.id, self.user)[-1].kind, "COMPLETED")

    async def test_cancel_after_commit_before_dispatch_does_not_restart_the_run(self) -> None:
        transaction = self.app.storage.transaction
        cancelled: list[bool] = []

        @contextmanager
        def cancel_on_commit() -> Iterator[Transaction]:
            with transaction() as tx:
                before = tx.runs.list_runs()
                yield tx
                after = tx.runs.list_runs()
            if len(after) > len(before):
                cancel = self.app.cancel(after[-1].run_id, context("debug"))
                with ThreadPoolExecutor(1) as pool:
                    cancelled.append(pool.submit(asyncio.run, cancel).result(timeout=2))

        with patch.object(self.app.storage, "transaction", cancel_on_commit):
            handle = await self.submit("材料", self.user)
        self.assertEqual(cancelled, [True])
        self.assertEqual((await self.app.wait(handle.id, self.user)).status, "CANCELLED")
        self.assertEqual(self.runtime.call_count, 0)
        self.assertEqual([e.kind for e in self.snapshot().events], ["PENDING", "CANCELLED"])
        audit = self.app.storage.query_audit(context("audit.read"))
        self.assertFalse([e for e in audit if e.action == "run.execute"])

    async def test_debug_grant_in_another_scope_cannot_cancel_owners_run(self) -> None:
        other = context("debug", "team-b")
        self.app.grants.grant(
            context("grant.manage", other.scope),
            self.draft.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        pause = SimulationPause()
        self.runtime.enqueue(SimulationPlan(pause=pause))
        handle = await self.entry.execute("材料", self.user)
        try:
            await asyncio.wait_for(pause.reached.wait(), 1)
            before = self.snapshot()
            with self.assertRaises(PermissionError):
                await self.app.cancel(handle.id, other)
            self.assertEqual(self.snapshot(), before)
            audit = self.app.storage.query_audit(
                context("audit.read", other.scope), request_id=other.request_id
            )
            self.assertEqual(
                [(e.action, e.decision, e.run_id) for e in audit],
                [("run.cancel", "deny", handle.id)],
            )
            self.assertTrue(await self.app.cancel(handle.id, context("debug")))
        finally:
            pause.release.set()
        self.assertEqual((await self.app.wait(handle.id, self.user)).status, "CANCELLED")

    async def test_wait_delivers_only_after_terminal_commit(self) -> None:
        transaction = self.app.storage.transaction
        observed: list[tuple[str, int, bool]] = []

        def observe() -> None:
            with transaction() as reader:
                (run,) = reader.runs.list_runs()
                mapping = reader.sessions.get_recovery_mapping(run.session_id)
                observed.append(
                    (run.status, len(reader.sessions.list_messages()), mapping is not None)
                )

        @contextmanager
        def watch_commit() -> Iterator[Transaction]:
            with transaction() as tx:
                before = tx.runs.list_events()
                yield tx
                after = tx.runs.list_events()
                terminal = before != after and after[-1].kind == "COMPLETED"
                if terminal:
                    observe()
            if terminal:
                observe()

        with patch.object(self.app.storage, "transaction", watch_commit):
            first = await self.entry.execute("材料", self.user)
            result = await asyncio.wait_for(self.app.wait(first.id, self.user), timeout=1)
        self.assertEqual(observed, [("RUNNING", 1, False), ("COMPLETED", 2, True)])
        self.assertEqual(result.reply, "合成回复")

    async def test_session_write_failure_rolls_back_terminal_event(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def reject_release() -> Iterator[Transaction]:
            with (
                transaction() as tx,
                patch.object(tx.sessions, "release_session", side_effect=OSError("会话写入失败")),
            ):
                yield tx

        first = await self.entry.execute("材料", self.user)
        with (
            patch.object(self.app.storage, "transaction", reject_release),
            self.assertRaises(RunInterrupted),
        ):
            await asyncio.wait_for(self.app.wait(first.id, self.user), timeout=1)
        self.assertEqual(self.runtime.call_count, 1)
        with transaction() as tx:
            self.assertEqual(
                [e.kind for e in tx.runs.list_events()], ["PENDING", "RUNNING", "DELTA", "DELTA"]
            )
            self.assertEqual(tx.sessions.list_sessions()[0].active_run_id, first.id)
            self.assertEqual(len(tx.sessions.list_messages()), 1)
            self.assertIsNone(tx.sessions.get_recovery_mapping(first.session_id))

    async def test_read_grant_must_survive_success_commit(self) -> None:
        first = await self.entry.execute("材料", self.user)
        await self.app.wait(first.id, self.user)
        transaction = self.app.storage.transaction

        @contextmanager
        def revoke() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    append(event)
                    if event.action == "run.get" and event.result == "success":
                        self.app.grants.revoke(
                            context("grant.manage"),
                            self.draft.agent_id,
                            self.user.principal_kind,
                            self.user.principal_id,
                        )

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        with (
            patch.object(self.app.storage, "transaction", revoke),
            self.assertRaises(PermissionError),
        ):
            self.app.get_run(first.id, self.user)

    async def test_execution_decision_audit_outage_blocks_engine_and_fails_closed(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def fail() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    if event.action == "run.execute" and event.decision == "allow":
                        raise PermissionError("审计设备拒写")
                    append(event)

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        with (
            patch.object(self.app.storage, "transaction", fail),
            self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
        ):
            first = await self.entry.execute("材料", self.user)
            result = await self.app.wait(first.id, self.user)
        self.assertEqual(self.runtime.call_count, 0)
        self.assertEqual((result.status, result.error_code), ("FAILED", "storage_failure"))
        logs = self.app.storage.query_audit(context("audit.read"))
        self.assertEqual(
            [e.reason_code for e in logs if e.action == "run.execute"], ["storage_failure"]
        )
