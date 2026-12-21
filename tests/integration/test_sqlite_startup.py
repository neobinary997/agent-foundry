import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource, TrustedIdentity
from agent_foundry.framework.agents import AgentCreationDenied
from agent_foundry.framework.audit import AuditDecision, AuditResult
from agent_foundry.framework.authorization import PrincipalKind
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


class SQLiteStartupTests(unittest.TestCase):
    def test_authorized_creation_cannot_silently_fall_back_to_memory(self) -> None:
        database = Path(self.enterContext(TemporaryDirectory())) / "test.sqlite"
        app = start(StorageBackend.SQLITE, sqlite_path=database)
        self.addCleanup(app.close)
        creator = context("agent.create")
        draft = app.create_agent("报告助手", creator)
        (event,) = app.storage.query_audit(context("audit.read"), request_id=creator.request_id)
        self.assertEqual(event.result, AuditResult.SUCCESS)
        app.close()
        reopened = start(StorageBackend.SQLITE, sqlite_path=database)
        self.addCleanup(reopened.close)
        with reopened.storage.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 1), draft)

    def test_reopen_preserves_revisions_and_denial_without_request_body(self) -> None:
        database = Path(self.enterContext(TemporaryDirectory())) / "test.sqlite"
        source = MockIdentitySource(
            {
                "user": TrustedIdentity(PrincipalKind.USER, "user", "reports"),
                "manager": TrustedIdentity(
                    PrincipalKind.USER, "manager", "reports", frozenset({"resource.manage"})
                ),
                "auditor": TrustedIdentity(
                    PrincipalKind.USER, "auditor", "reports", frozenset({"audit.read"})
                ),
            }
        )
        app = start(StorageBackend.SQLITE, sqlite_path=database, identity_source=source)
        try:
            with self.assertRaises(AgentCreationDenied) as rejected:
                app.dispatch(
                    "user", "synthetic-private-name", lambda ctx, name: app.create_agent(name, ctx)
                )
            saved = [
                app.dispatch(
                    "manager",
                    config,
                    lambda ctx, value: app.resources.save_provider(ctx, "reports", "报告", value),
                )
                for config in (CONFIG, replace(CONFIG, model="updated"))
            ]
        finally:
            app.close()

        reopened = start(StorageBackend.SQLITE, sqlite_path=database, identity_source=source)
        self.addCleanup(reopened.close)
        auditor = reopened.dispatch("auditor", "", lambda ctx, _: ctx)
        (denied,) = reopened.storage.query_audit(auditor, request_id=rejected.exception.request_id)
        self.assertEqual(denied.decision, AuditDecision.DENY)
        self.assertNotIn("synthetic-private-name", repr(denied))
        for revision in saved:
            read = reopened.dispatch(
                "manager",
                revision.revision,
                lambda ctx, number: reopened.resources.get_provider(ctx, "reports", number),
            )
            self.assertEqual(read, revision)
