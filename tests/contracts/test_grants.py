import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditResult
from agent_foundry.framework.authorization import AgentAction, AgentGrant, GrantKey, PrincipalKind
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


class SQLiteGrantTests(unittest.TestCase):
    def setUp(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "grant.sqlite"
        self.storage = SQLiteStorage(path)
        self.addCleanup(self.storage.close)

    def test_grants_are_explicitly_unsupported(self) -> None:
        with self.assertRaises(NotImplementedError), self.storage.transaction() as tx:
            _ = tx.grants

    def test_audit_never_silently_discards_grant_metadata(self) -> None:
        caller = context("grant.manage")
        key = GrantKey(PrincipalKind.USER, "alice", caller.scope, "agent-1")
        snapshot = AgentGrant("grant-1", key, frozenset({AgentAction.EDIT}))
        event = AuditEvent(
            caller,
            AuditAction.AGENT_GRANT,
            key.agent_id,
            result=AuditResult.SUCCESS,
            grant=snapshot,
        )
        with self.assertRaises(NotImplementedError), self.storage.transaction() as tx:
            tx.audit.append(event)
        self.assertFalse(
            self.storage.query_audit(context("audit.read"), request_id=caller.request_id)
        )
