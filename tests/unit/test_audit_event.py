import unittest
from dataclasses import FrozenInstanceError, asdict

from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditEvent, AuditResult
from agent_foundry.framework.authorization import CallContext, PrincipalKind


class AuditEventTests(unittest.TestCase):
    def setUp(self) -> None:
        self.caller = CallContext(
            PrincipalKind.SERVICE, "service-1", "team-a", frozenset({"private"}), "request-1"
        )

    def test_only_structured_metadata_is_retained(self) -> None:
        event = AuditEvent(
            self.caller,
            action=AuditAction.AGENT_CREATE,
            target_id="agent-1",
            decision=AuditDecision.ALLOW,
        )
        self.assertEqual(event.principal_kind, PrincipalKind.SERVICE)
        self.assertEqual(event.principal_id, self.caller.principal_id)
        self.assertEqual(event.scope, self.caller.scope)
        self.assertEqual(event.request_id, self.caller.request_id)
        self.assertIsNotNone(event.occurred_at.tzinfo)
        self.assertNotIn("private", str(asdict(event)))
        for name in ("scope", "principal_id", "request_id"):
            with self.subTest(name=name), self.assertRaises(FrozenInstanceError):
                setattr(event, name, "overwritten")
        for name in ("body", "credential", "tool_payload"):
            self.assertNotIn(name, asdict(event))

    def test_rejects_unstructured_target_and_ambiguous_outcome(self) -> None:
        with self.assertRaises(ValueError):
            AuditEvent(
                self.caller,
                action=AuditAction.AGENT_CREATE,
                target_id='{"body":"synthetic"}',
                decision=AuditDecision.ALLOW,
            )
        with self.assertRaises(ValueError):
            AuditEvent(
                self.caller,
                action=AuditAction.AGENT_CREATE,
                target_id="agent-1",
                decision=AuditDecision.DENY,
                result=AuditResult.SUCCESS,
            )
        with self.assertRaises(ValueError):
            AuditEvent(self.caller, action=AuditAction.AGENT_CREATE, target_id="agent-1")
