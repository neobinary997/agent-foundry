import unittest
from unittest.mock import patch
from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.authorization import CallContext, PrincipalKind
from agent_foundry.framework.interfaces.storage import Storage


def context(permission: str, scope: str = "team-a") -> CallContext:
    return CallContext(PrincipalKind.USER, "user-1", scope, frozenset({permission}), uuid4().hex)


def denial() -> AuditEvent:
    return AuditEvent(
        context("history.read"),
        action=AuditAction.AGENT_CREATE,
        target_id="agent-1",
        decision=AuditDecision.DENY,
        reason_code=AuditReason.PERMISSION_DENIED,
    )


class AuditStorageContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()

    def read(self, request_id: str) -> tuple[AuditEvent, ...]:
        return self.storage.query_audit(context("audit.read"), request_id=request_id)

    def test_closed_instance_cannot_accept_new_requests(self) -> None:
        self.storage.close()
        self.storage.close()
        with (
            self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
            self.assertRaises(RuntimeError),
        ):
            self.storage.query_audit(context("audit.read"))

    def test_pre_run_denial_visible_after_commit(self) -> None:
        event = denial()
        with self.storage.transaction() as tx:
            tx.audit.append(event)
        self.assertEqual(self.read(event.request_id), (event,))
        self.assertNotEqual(event.audit_id, event.request_id)
        self.assertIsNone(event.run_id)
        self.assertIsNone(event.session_id)

    def test_rollback_discards_only_uncommitted_events(self) -> None:
        first, second = denial(), denial()
        with self.storage.transaction() as tx:
            tx.audit.append(first)
        with self.assertRaisesRegex(RuntimeError, "rollback"), self.storage.transaction() as tx:
            tx.audit.append(second)
            raise RuntimeError("rollback")
        self.assertEqual(self.read(first.request_id), (first,))
        self.assertEqual(self.read(second.request_id), ())

    def test_duplicate_id_aborts_the_entire_transaction(self) -> None:
        first, second = denial(), denial()
        with self.storage.transaction() as tx:
            tx.audit.append(first)
        with self.assertRaises(ValueError), self.storage.transaction() as tx:
            tx.audit.append(second)
            tx.audit.append(first)
        self.assertEqual(self.read(first.request_id), (first,))
        self.assertEqual(self.read(second.request_id), ())

    def test_closed_transaction_cannot_append(self) -> None:
        event = denial()
        with self.storage.transaction() as tx:
            audit = tx.audit
        with self.assertRaises(RuntimeError):
            audit.append(event)
        self.assertEqual(self.read(event.request_id), ())

    def test_decision_and_unconfirmed_result_are_independent_events(self) -> None:
        caller = context("agent.create")
        decision = AuditEvent(
            caller,
            action=AuditAction.AGENT_CREATE,
            target_id="agent-1",
            decision=AuditDecision.ALLOW,
        )
        result = AuditEvent(
            caller, action=AuditAction.AGENT_CREATE, target_id="agent-1", result=AuditResult.UNKNOWN
        )
        with self.storage.transaction() as tx:
            tx.audit.append(decision)
        with self.storage.transaction() as tx:
            tx.audit.append(result)
        self.assertNotEqual(decision.audit_id, result.audit_id)
        self.assertEqual(self.read(caller.request_id), (decision, result))

    def test_query_is_scoped_and_both_access_decisions_are_audited(self) -> None:
        event = denial()
        with self.storage.transaction() as tx:
            tx.audit.append(event)
        reader = context("history.read")
        with self.assertRaises(PermissionError):
            self.storage.query_audit(reader, request_id=event.request_id)
        (denied,) = self.read(reader.request_id)
        self.assertEqual(denied.action, AuditAction.AUDIT_READ)
        self.assertEqual(denied.decision, AuditDecision.DENY)
        auditor = context("audit.read", scope="team-b")
        self.assertEqual(self.storage.query_audit(auditor, request_id=event.request_id), ())
        self.assertEqual(self.read(auditor.request_id), ())
        decision, result = self.storage.query_audit(context("audit.read", scope="team-b"))
        for record in (decision, result):
            self.assertEqual(record.request_id, auditor.request_id)
            self.assertEqual(record.scope, "team-b")
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(result.result, AuditResult.SUCCESS)

    def test_untrusted_query_filter_cannot_prevent_audit_or_leak_into_events(self) -> None:
        reader = context("history.read")
        unsafe_filter = '{"body":"synthetic"}'
        with self.assertRaises(PermissionError):
            self.storage.query_audit(reader, request_id=unsafe_filter)
        (denied,) = self.read(reader.request_id)
        self.assertEqual(denied.decision, AuditDecision.DENY)
        self.assertEqual(denied.target_id, "audit_logs")
        self.assertNotIn("synthetic", str(denied))

    def test_unavailable_audit_blocks_query_and_alerts_without_query_contents(self) -> None:
        reader = context("audit.read")
        outage = OSError("synthetic-storage-error")
        with (
            patch.object(self.storage, "transaction", side_effect=outage),
            self.assertLogs("agent_foundry.framework.audit", level="ERROR") as alerts,
            self.assertRaises(OSError) as caught,
        ):
            self.storage.query_audit(reader, request_id="synthetic-private-filter")
        self.assertIs(caught.exception, outage)
        self.assertIn(reader.request_id, alerts.output[0])
        self.assertNotIn("synthetic", str(alerts.output))
