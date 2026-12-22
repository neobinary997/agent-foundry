import unittest

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import (
    ExternalIdentity,
    IdentityRejected,
    MockIdentitySource,
    TrustedIdentity,
)
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditEvent, AuditReason
from agent_foundry.framework.authorization import CallContext, PrincipalKind
from agent_foundry.runtimes.simulated import SimulatedRuntime


class ReportHost:
    def identify(self, subject: str) -> TrustedIdentity | None:
        if subject not in {"writer", "auditor"}:
            return None
        permissions = frozenset({"audit.read"}) if subject == "auditor" else frozenset[str]()
        return TrustedIdentity(PrincipalKind.USER, subject, "reports", permissions)


class StartupTests(unittest.TestCase):
    def test_mock_accounts_are_stable_across_channels_and_ignore_message_claims(self) -> None:
        bindings = [
            (ExternalIdentity("web", "console", account.value), account) for account in Account
        ]
        bindings.extend(
            (ExternalIdentity("feishu", "bot", f"ou_{account}"), account) for account in Account
        )
        source = MockIdentitySource(bindings=bindings)
        bindings.clear()
        app = start(StorageBackend.MEMORY, identity_source=source)
        self.addCleanup(app.close)
        spoofed = {"principal_id": "admin", "permissions": ["audit.read"], "scope": "other"}
        for account in ("admin", "developer", "tester", "user", "auditor"):
            callers = [
                app.dispatch(host, spoofed, lambda ctx, _: ctx)
                for host in (
                    account,
                    f"web:{account}",
                    f"feishu:{account}",
                    ExternalIdentity("web", "console", account),
                    ExternalIdentity("feishu", "bot", f"ou_{account}"),
                )
            ]
            self.assertEqual(len({c.request_id for c in callers}), 5)
            self.assertEqual(
                {(c.principal_kind, c.principal_id, c.scope) for c in callers},
                {(PrincipalKind.USER, account, "development")},
            )
            self.assertEqual(len({c.permissions for c in callers}), 1)
            self.assertEqual(
                "audit.read" in callers[0].permissions, account in {"admin", "auditor"}
            )
        for unknown in (None, "", "guest", "web:unknown", "email:admin", "web:feishu:admin"):
            with self.assertRaises(IdentityRejected):
                app.dispatch(unknown, spoofed, lambda ctx, _: ctx)

    def test_requests_share_the_selected_store_only_within_one_instance(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=ReportHost())

        def record_denial(context: CallContext, target: str) -> AuditEvent:
            event = AuditEvent(
                context,
                action=AuditAction.AGENT_CREATE,
                target_id=target,
                decision=AuditDecision.DENY,
                reason_code=AuditReason.PERMISSION_DENIED,
            )
            with app.storage.transaction() as transaction:
                transaction.audit.append(event)
            return event

        event = app.dispatch("writer", "report", record_denial)
        reader = app.dispatch("auditor", "", lambda context, _: context)
        self.assertNotEqual(reader.request_id, event.request_id)
        self.assertEqual(app.storage.query_audit(reader, request_id=event.request_id), (event,))

        other = start(StorageBackend.MEMORY, identity_source=ReportHost())
        auditor = other.dispatch("auditor", "", lambda context, _: context)
        self.assertEqual(other.storage.query_audit(auditor, request_id=event.request_id), ())

    def test_unconfigured_host_has_no_implicit_authority(self) -> None:
        with self.assertRaises(IdentityRejected):
            start(StorageBackend.MEMORY).dispatch(None, "admin", lambda context, _: context)

    def test_startup_registers_a_fresh_simulator_by_name(self) -> None:
        first = start(StorageBackend.MEMORY).runtimes.resolve("simulated")
        second = start(StorageBackend.MEMORY).runtimes.resolve("simulated")
        self.assertIsInstance(first, SimulatedRuntime)
        self.assertIsNot(first, second)
