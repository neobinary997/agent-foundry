from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditResult
from agent_foundry.framework.authorization import AgentAction, PrincipalKind
from agent_foundry.storage.memory import MemoryStorage
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import grant_contract
from tests.contracts.audit_contract import context


class MemoryGrantContract(grant_contract.GrantContract):
    def create_storage(self) -> MemoryStorage:
        return MemoryStorage()

    def test_conflicting_grant_cannot_overwrite_newer_actions_or_leave_success_audit(self) -> None:
        initial = self.grants.grant(
            context("grant.manage"),
            self.agent_id,
            PrincipalKind.USER,
            "alice",
            frozenset({AgentAction.EDIT}),
        )
        stale = replace(initial, actions=initial.actions | {AgentAction.DEBUG})
        caller = context("grant.manage")
        with self.assertRaisesRegex(RuntimeError, "并发"), self.storage.transaction() as tx:
            tx.grants.save_grant(stale)
            tx.audit.append(
                AuditEvent(
                    caller,
                    AuditAction.AGENT_GRANT,
                    self.agent_id,
                    result=AuditResult.SUCCESS,
                    grant=stale,
                )
            )
            current = self.grants.grant(
                self.manager,
                self.agent_id,
                PrincipalKind.USER,
                "alice",
                frozenset({AgentAction.INVOKE}),
            )
        self.assertEqual(self.grants.current_grant(self.alice, self.agent_id), current)
        self.assertFalse(
            self.storage.query_audit(context("audit.read"), request_id=caller.request_id)
        )


class SQLiteGrantContract(grant_contract.GrantContract):
    def create_storage(self) -> SQLiteStorage:
        directory = self.enterContext(TemporaryDirectory())
        return SQLiteStorage(Path(directory) / "grant.sqlite")
