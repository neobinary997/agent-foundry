import asyncio
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.execution.submission import RunInterrupted
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.audit_contract import context
from tests.contracts.submission_contract import configure


class ExecutionContract(unittest.IsolatedAsyncioTestCase):
    backend = StorageBackend.MEMORY

    def setUp(self) -> None:
        path = None
        if self.backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "execution.sqlite"
        self.app = start(
            self.backend, sqlite_path=path, retain_messages=True, retain_native_history=True
        )
        self.addCleanup(self.app.close)
        self.user = context("debug")
        self.draft = configure(self.app)
        self.entry = self.app.get_draft_agent(self.draft, self.user)
        runtime = self.app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        self.runtime = runtime

    async def test_start_commit_rollback_keeps_pending_only(self) -> None:
        await self.check_commit_fault("RUNNING", ["PENDING"], 0)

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

    async def test_terminal_commit_rollback_never_delivers_success(self) -> None:
        await self.check_commit_fault("COMPLETED", ["PENDING", "RUNNING"], 1)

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
            self.assertEqual([e.kind for e in tx.runs.list_events()], ["PENDING", "RUNNING"])
            self.assertEqual(tx.sessions.list_sessions()[0].active_run_id, first.id)
            self.assertEqual(len(tx.sessions.list_messages()), 1)
            self.assertIsNone(tx.sessions.get_recovery_mapping(first.session_id))

    async def check_commit_fault(self, kind: str, expected: list[str], calls: int) -> None:
        transaction = self.app.storage.transaction
        staged = []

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
                            tx.runs.list_runs()[0].status,
                            len(tx.sessions.list_messages()),
                            tx.sessions.get_recovery_mapping(session.session_id) is not None,
                        )
                    )
                    raise OSError("提交故障")

        with patch.object(self.app.storage, "transaction", fail_commit):
            first = await self.entry.execute("材料", self.user)
            with self.assertRaises(RunInterrupted):
                await asyncio.wait_for(self.app.wait(first.id, self.user), timeout=1)
        self.assertEqual(staged, [(kind, 1 + calls, bool(calls))])
        self.assertEqual(self.runtime.call_count, calls)
        result = self.app.get_run(first.id, self.user)
        self.assertEqual(result.status, expected[-1])
        self.assertIsNone(result.reply)
        with transaction() as tx:
            self.assertEqual([e.kind for e in tx.runs.list_events()], expected)
            self.assertEqual(len(tx.sessions.list_messages()), 1)
            self.assertIsNone(tx.sessions.get_recovery_mapping(first.session_id))
            self.assertEqual(tx.sessions.list_sessions()[0].active_run_id, first.id)
        audit = self.app.storage.query_audit(context("audit.read"))
        self.assertFalse(any(e.action == "run.wait" and e.result == "success" for e in audit))
        self.assertTrue(
            any(
                e.action == "run.execute"
                and e.run_id == first.id
                and e.reason_code == "storage_failure"
                for e in audit
            )
        )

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
