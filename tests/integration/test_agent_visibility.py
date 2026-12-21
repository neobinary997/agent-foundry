import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource, TrustedIdentity
from agent_foundry.framework.audit import AuditDecision, AuditReason
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind
from tests.contracts.audit_contract import context
from tests.contracts.test_agent_visibility import assert_unpublished


class VisibilityDispatchTests(unittest.TestCase):
    def test_only_the_authorized_service_can_distinguish_an_unpublished_agent(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                self.check_dispatch(backend)

    def check_dispatch(self, backend: StorageBackend) -> None:
        service = TrustedIdentity(PrincipalKind.SERVICE, "svc/reports", "team-a")
        source = MockIdentitySource(
            {
                "service": service,
                "user": replace(service, principal_kind=PrincipalKind.USER),
                "other": replace(service, scope="team-b"),
            }
        )
        path = None
        if backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "visibility.sqlite"
        app = start(backend, sqlite_path=path, identity_source=source)
        self.addCleanup(app.close)
        agent_id = app.create_agent("报告助手", context("agent.create")).agent_id
        manager = context("grant.manage")
        app.grants.grant(
            manager,
            agent_id,
            service.principal_kind,
            service.principal_id,
            frozenset({AgentAction.INVOKE}),
        )

        def check_denied(caller: CallContext, target: str) -> None:
            self.assertEqual(app.list_agents(caller), ())
            with self.assertRaisesRegex(PermissionError, "agent.invoke"):
                app.get_agent(target, caller)
            (denied,) = app.storage.query_audit(
                context("audit.read", caller.scope), request_id=caller.request_id
            )
            self.assertEqual(denied.decision, AuditDecision.DENY)
            self.assertEqual(denied.reason_code, AuditReason.PERMISSION_DENIED)
            self.assertEqual(denied.principal_kind, caller.principal_kind)
            self.assertEqual(denied.principal_id, caller.principal_id)
            self.assertEqual(denied.target_id, target)

        app.dispatch(
            "service",
            agent_id,
            lambda caller, target: assert_unpublished(self, app, target, caller),
        )
        app.dispatch("service", "unknown", check_denied)
        app.dispatch("user", agent_id, check_denied)
        app.dispatch("other", agent_id, check_denied)
        app.grants.revoke(manager, agent_id, service.principal_kind, service.principal_id)
        app.dispatch("service", agent_id, check_denied)
