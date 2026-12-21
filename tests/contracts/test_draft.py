from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.framework.agents import AgentService
from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditReason, AuditResult
from agent_foundry.framework.authorization import AgentAction, PrincipalKind
from agent_foundry.framework.authorization.service import GrantService
from agent_foundry.framework.interfaces.agents import DraftConflict
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.storage.memory import MemoryStorage
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import draft_contract
from tests.contracts.audit_contract import context


class MemoryDraftContract(draft_contract.DraftContract):
    def create_storage(self) -> MemoryStorage:
        return MemoryStorage()

    def test_revoke_after_edit_check_blocks_memory_commit(self) -> None:
        transaction = self.storage.transaction
        manager = GrantService(self.storage)

        @contextmanager
        def revoke_before_commit() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    append(event)
                    if (
                        event.action == AuditAction.DRAFT_SAVE
                        and event.result == AuditResult.SUCCESS
                    ):
                        manager.revoke(
                            context("grant.manage"),
                            self.draft.agent_id,
                            self.editor.principal_kind,
                            self.editor.principal_id,
                        )

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        with (
            patch.object(self.storage, "transaction", revoke_before_commit),
            self.assertRaises(DraftConflict),
        ):
            self.service.save_draft(self.draft, {"engine": "simulated"}, self.editor)
        self.assertIsNone(manager.current_grant(self.editor, self.draft.agent_id))
        with self.storage.transaction() as tx:
            self.assertIsNone(tx.agents.get_draft(self.draft.agent_id, 2))
        _, outcome = self.storage.query_audit(
            context("audit.read"), request_id=self.editor.request_id
        )
        self.assertEqual(outcome.result, AuditResult.FAILURE)
        self.assertEqual(outcome.reason_code, AuditReason.CONFLICT)


class SQLiteDraftContract(draft_contract.DraftContract):
    def create_storage(self) -> SQLiteStorage:
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "draft.sqlite"
        return SQLiteStorage(self.path)

    def test_reopen_checks_editor_identity_scope_and_revocation(self) -> None:
        worker = replace(context("none"), principal_kind=PrincipalKind.SERVICE)
        other = context("none", "team-b")
        for actor in (worker, other):
            GrantService(self.storage).grant(
                context("grant.manage", actor.scope),
                self.draft.agent_id,
                actor.principal_kind,
                actor.principal_id,
                frozenset({AgentAction.INVOKE}),
            )
        self.storage.close()
        reopened = SQLiteStorage(self.path)
        self.addCleanup(reopened.close)
        service = AgentService(reopened)
        for actor in (worker, other):
            with self.assertRaises(PermissionError):
                service.save_draft(self.draft, {"engine": "simulated"}, actor)
            (event,) = reopened.query_audit(
                context("audit.read", actor.scope), request_id=actor.request_id
            )
            self.assertEqual(event.reason_code, AuditReason.PERMISSION_DENIED)
        saved = service.save_draft(self.draft, {"engine": "simulated"}, self.editor)
        GrantService(reopened).revoke(
            context("grant.manage"),
            self.draft.agent_id,
            self.editor.principal_kind,
            self.editor.principal_id,
        )
        reopened.close()
        after_revoke = SQLiteStorage(self.path)
        self.addCleanup(after_revoke.close)
        with self.assertRaises(PermissionError):
            AgentService(after_revoke).save_draft(saved, {"instructions": "x"}, context("editor"))
        with after_revoke.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(saved.agent_id, 2), saved)
            self.assertIsNone(tx.agents.get_draft(saved.agent_id, 3))
