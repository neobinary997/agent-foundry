import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditResult
from agent_foundry.framework.interfaces.storage import Transaction
from tests.contracts import execution_contract, submission_contract
from tests.contracts.audit_contract import context


class MemorySubmissionTests(submission_contract.SubmissionContract):
    async def test_duplicate_success_audit_id_rolls_back_at_commit(self) -> None:
        existing = self.app.storage.query_audit(context("audit.read"))[0]
        before = self.snapshot()
        user = context("debug")
        with (
            patch(
                "agent_foundry.framework.audit.events.uuid4",
                side_effect=[uuid4(), UUID(existing.audit_id), uuid4()],
            ),
            self.assertRaisesRegex(ValueError, "审计 ID 重复"),
        ):
            await self.entry.execute("失败材料", user)
        self.assertEqual(self.snapshot(), before)
        self.assert_failure(user)
        await self.entry.execute("重试", context("debug"))
        self.assertEqual(len(self.snapshot().sessions), 1)

    def test_concurrent_submissions_compete_for_the_last_slot_at_commit(self) -> None:
        app = start(StorageBackend.MEMORY, pending_capacity=1)
        self.addCleanup(app.close)
        entry = app.get_draft_agent(submission_contract.configure(app), context("debug"))
        self.enterContext(app._pending.slot())
        barrier = Barrier(2, timeout=5)
        transaction = app.storage.transaction

        @contextmanager
        def synchronized() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    append(event)
                    if (
                        event.action == AuditAction.RUN_SUBMIT
                        and event.result == AuditResult.SUCCESS
                    ):
                        barrier.wait()

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        with patch.object(app.storage, "transaction", synchronized), ThreadPoolExecutor(2) as pool:
            futures = [
                pool.submit(asyncio.run, entry.execute("报告", context("debug"))) for _ in range(2)
            ]
        errors = [f.exception() for f in futures if f.exception() is not None]
        self.assertEqual(len(errors), 1)
        self.assertRegex(str(errors[0]), "容量")
        with self.assertRaisesRegex(RuntimeError, "容量"):
            asyncio.run(entry.execute("报告", context("debug")))
        with app.storage.transaction() as tx:
            self.assertEqual(len(tx.sessions.list_sessions()), 1)
            self.assertEqual(len(tx.runs.list_runs()), 1)
        results = [
            e
            for e in app.storage.query_audit(context("audit.read"))
            if e.action == AuditAction.RUN_SUBMIT and e.result
        ]
        self.assertCountEqual(
            [e.reason_code for e in results], [None, "capacity_exceeded", "capacity_exceeded"]
        )

    async def test_revocation_between_staging_and_commit_aborts_the_turn(self) -> None:
        transaction = self.app.storage.transaction
        user = context("debug")

        @contextmanager
        def revoke() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    append(event)
                    if (
                        event.action == AuditAction.RUN_SUBMIT
                        and event.result == AuditResult.SUCCESS
                    ):
                        self.app.grants.revoke(
                            context("grant.manage"),
                            self.draft.agent_id,
                            user.principal_kind,
                            user.principal_id,
                        )

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        before = self.snapshot()
        with (
            patch.object(self.app.storage, "transaction", revoke),
            self.assertRaises(PermissionError),
        ):
            await self.entry.execute("失败材料", user)
        self.assertEqual(self.snapshot(), before)
        self.assert_failure(user, "permission_denied")

    async def test_incomplete_submissions_cannot_commit_through_storage(self) -> None:
        await self.entry.execute("基线", context("debug"))
        before = self.snapshot()
        session = replace(before.sessions[0], session_id="new", active_run_id="next")
        run = replace(before.runs[0], session_id="new", run_id="next")
        with self.assertRaises(ValueError), self.app.storage.transaction() as tx:
            tx.sessions.insert_session(session)
            tx.runs.insert_run(run, 2)
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(ValueError), self.app.storage.transaction() as tx:
            tx.sessions.insert_session(session)
        self.assertEqual(self.snapshot(), before)

    async def test_closed_queue_rejects_a_live_entry(self) -> None:
        user = context("debug")
        self.app._pending.close()
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, "已关闭"):
            await self.entry.execute("失败材料", user)
        self.assertEqual(self.snapshot(), before)
        self.assert_failure(user, "queue_closed")

    async def test_storage_rejects_mutable_tool_limits_and_bad_sequence_numbers(self) -> None:
        import json

        await self.entry.execute("基线", context("debug"))
        before = self.snapshot()
        session = replace(before.sessions[0], session_id="new", active_run_id="next")
        run = replace(before.runs[0], session_id="new", run_id="next")
        for target, invalid in (
            (session, '{"initial_tools":[]}'),
            (session, '{"purpose":"prod"}'),
            (session, '{"release_seq":1}'),
            (session, '{"experiment_id":"unrelated"}'),
            (run, '{"status":"RUNNING"}'),
            (before.events[0], '{"kind":"RUNNING"}'),
            (before.messages[0], '{"role":"assistant"}'),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replace(target, **json.loads(invalid))
        with self.assertRaises(ValueError), self.app.storage.transaction() as tx:
            tx.sessions.insert_session(session)
            tx.runs.insert_run(run, 2)
            tx.runs.append_event(replace(before.events[0], run_id="next", sequence=True))
        self.assertEqual(self.snapshot(), before)


class MemoryExecutionTests(execution_contract.ExecutionContract):
    pass
