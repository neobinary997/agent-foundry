import unittest

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource, TrustedIdentity
from agent_foundry.framework.authorization import (
    AgentAction,
    AgentGrant,
    CallContext,
    PrincipalKind,
)
from tests.contracts.audit_contract import context


class GrantTests(unittest.TestCase):
    def test_host_service_id_keeps_its_namespace_through_grant_and_lookup(self) -> None:
        source = MockIdentitySource(
            {
                "service": TrustedIdentity(PrincipalKind.SERVICE, "svc/reports", "team-a"),
                "other": TrustedIdentity(PrincipalKind.SERVICE, "reports", "team-a"),
            }
        )
        app = start(StorageBackend.MEMORY, identity_source=source)
        self.addCleanup(app.close)
        draft = app.create_agent("报告助手", context("agent.create"))

        def lookup(caller: CallContext, _: str) -> AgentGrant | None:
            return app.grants.current_grant(caller, draft.agent_id)

        self.assertIsNone(app.dispatch("service", "", lookup))
        granted = app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            PrincipalKind.SERVICE,
            "svc/reports",
            frozenset({AgentAction.INVOKE}),
        )
        self.assertEqual(app.dispatch("service", "", lookup), granted)
        self.assertIsNone(app.dispatch("other", "", lookup))

    def test_explicit_invocation_grant_leaves_agent_unpublished(self) -> None:
        app = start(StorageBackend.MEMORY)
        self.addCleanup(app.close)
        creator = context("agent.create")
        draft = app.create_agent("报告助手", creator)
        alice = CallContext(PrincipalKind.USER, "alice", "team-a", frozenset(), "read")
        self.assertIsNone(app.grants.current_grant(creator, draft.agent_id))
        self.assertIsNone(app.grants.current_grant(alice, draft.agent_id))

        granted = app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            alice.principal_kind,
            alice.principal_id,
            frozenset({AgentAction.INVOKE}),
        )

        self.assertEqual(app.grants.current_grant(alice, draft.agent_id), granted)
        self.assertEqual(granted.actions, {AgentAction.INVOKE})
        with app.storage.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertIsNone(agent.current_release_seq)
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 1), draft)
