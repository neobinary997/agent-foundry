import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.framework.agents import AgentService
from agent_foundry.framework.audit import AuditDecision, AuditReason, AuditResult
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind
from agent_foundry.framework.authorization.service import GrantService
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts.audit_contract import context


class SQLiteGrantLifecycleTests(unittest.TestCase):
    def test_reopen_expiry_revoke_and_regrant_preserve_audit(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "grants.sqlite"
        now = datetime(2030, 1, 1, tzinfo=UTC)
        alice = CallContext(PrincipalKind.USER, "alice", "team-a", frozenset(), "read")
        worker = replace(alice, principal_kind=PrincipalKind.SERVICE)
        other = replace(alice, scope="team-b")
        manager = context("grant.manage")
        with closing(SQLiteStorage(path)) as storage:
            agent = AgentService(storage).create_agent("助手", context("agent.create")).agent_id
            service = GrantService(storage, clock=lambda: now)
            initial = service.grant(
                manager,
                agent,
                PrincipalKind.USER,
                "alice",
                frozenset({AgentAction.EDIT}),
                expires_at=now + timedelta(hours=1),
            )
            worker_grant = service.grant(
                context("grant.manage"),
                agent,
                worker.principal_kind,
                worker.principal_id,
                frozenset({AgentAction.INVOKE}),
            )
            other_grant = service.grant(
                context("grant.manage", other.scope),
                agent,
                other.principal_kind,
                other.principal_id,
                frozenset({AgentAction.READ_OWN_HISTORY}),
            )
            original_events = storage.query_audit(
                context("audit.read"), request_id=manager.request_id
            )
        with closing(SQLiteStorage(path)) as storage:
            service = GrantService(storage, clock=lambda: now)
            self.assertEqual(service.current_grant(alice, agent), initial)
        now += timedelta(hours=1)
        revoked_by = context("grant.manage")
        with closing(SQLiteStorage(path)) as storage:
            service = GrantService(storage, clock=lambda: now)
            self.assertIsNone(service.current_grant(alice, agent))
            self.assertEqual(service.current_grant(worker, agent), worker_grant)
            self.assertEqual(service.current_grant(other, agent), other_grant)
            service.grant(
                context("grant.manage"),
                agent,
                alice.principal_kind,
                alice.principal_id,
                frozenset({AgentAction.INVOKE}),
            )
            service.revoke(revoked_by, agent, alice.principal_kind, alice.principal_id)
        with closing(SQLiteStorage(path)) as storage:
            service = GrantService(storage, clock=lambda: now)
            self.assertIsNone(service.current_grant(alice, agent))
            self.assertEqual(service.current_grant(worker, agent), worker_grant)
            self.assertEqual(service.current_grant(other, agent), other_grant)
            regrant = service.grant(
                context("grant.manage"),
                agent,
                PrincipalKind.USER,
                "alice",
                frozenset({AgentAction.DEBUG}),
            )
            self.assertEqual(regrant.grant_id, initial.grant_id)
            self.assertEqual(regrant.actions, {AgentAction.DEBUG})
            self.assertEqual(service.current_grant(alice, agent), regrant)
            self.assertEqual(
                storage.query_audit(context("audit.read"), request_id=manager.request_id),
                original_events,
            )
            _, revoked = storage.query_audit(
                context("audit.read"), request_id=revoked_by.request_id
            )
            self.assertTrue(revoked.grant_revoked)
            self.assertEqual(revoked.granted_actions, {AgentAction.INVOKE})
        with closing(SQLiteStorage(path)) as storage:
            self.assertEqual(
                GrantService(storage, clock=lambda: now).current_grant(alice, agent), regrant
            )

    def test_reopen_after_revoke_audit_failure_preserves_original_grant(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "grant-fault.sqlite"
        connection = sqlite3.connect(path, isolation_level=None, cached_statements=0)
        with patch("sqlite3.connect", return_value=connection):
            storage = SQLiteStorage(path)
        self.addCleanup(storage.close)
        subject = context("none")
        agent = AgentService(storage).create_agent("助手", context("agent.create")).agent_id
        service = GrantService(storage)
        original = service.grant(
            context("grant.manage"),
            agent,
            subject.principal_kind,
            subject.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        writes = 0

        def authorize(code: int, name: str | None, *_: str | None) -> int:
            nonlocal writes
            if code == sqlite3.SQLITE_INSERT and name == "audit_logs":
                writes += 1
                # 放行决定，只拒绝与撤权同一事务的成功审计。
                if writes == 2:
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(authorize)
        manager = context("grant.manage")
        with self.assertRaises(sqlite3.DatabaseError) as caught:
            service.revoke(manager, agent, subject.principal_kind, subject.principal_id)
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_AUTH)
        storage.close()
        with closing(SQLiteStorage(path)) as reopened:
            self.assertEqual(GrantService(reopened).current_grant(subject, agent), original)
            decision, result = reopened.query_audit(
                context("audit.read"), request_id=manager.request_id
            )
            self.assertEqual(decision.decision, AuditDecision.ALLOW)
            self.assertEqual(result.result, AuditResult.FAILURE)
            self.assertEqual(result.reason_code, AuditReason.STORAGE_FAILURE)
