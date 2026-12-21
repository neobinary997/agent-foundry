import unittest
from collections.abc import Iterator
from contextlib import contextmanager

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource, TrustedIdentity
from agent_foundry.framework.agents import AgentCreationDenied, AgentService
from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditReason, AuditResult
from agent_foundry.framework.authorization import CallContext, PrincipalKind
from agent_foundry.framework.execution import RuntimeRegistry
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.storage.memory import MemoryStorage


class CreateAgentTests(unittest.TestCase):
    def test_authenticated_caller_without_permission_leaves_only_a_request_audit(self) -> None:
        source = MockIdentitySource(
            {"caller": TrustedIdentity(PrincipalKind.USER, "alice", "team")}
        )
        app = start(StorageBackend.MEMORY, identity_source=source)
        auditor = CallContext(
            PrincipalKind.USER, "auditor", "team", frozenset({"audit.read"}), "read"
        )
        submitted_contexts: list[CallContext] = []

        def create(context: CallContext, name: str) -> None:
            submitted_contexts.append(context)
            app.create_agent(name, context)

        name = '{"principal_id":"admin","permissions":["agent.create"],"body":"synthetic"}'
        with self.assertRaises(AgentCreationDenied) as rejected:
            app.dispatch("caller", name, create)

        (submitted,) = submitted_contexts
        self.assertEqual(rejected.exception.request_id, submitted.request_id)
        (event,) = app.storage.query_audit(auditor, request_id=submitted.request_id)
        self.assertEqual(event.request_id, submitted.request_id)
        self.assertNotEqual(event.audit_id, submitted.request_id)
        self.assertEqual(event.principal_kind, PrincipalKind.USER)
        self.assertEqual(event.principal_id, "alice")
        self.assertEqual(event.scope, "team")
        self.assertEqual(event.action, AuditAction.AGENT_CREATE)
        self.assertEqual(event.target_id, "agents")
        self.assertEqual(event.decision, AuditDecision.DENY)
        self.assertEqual(event.reason_code, AuditReason.PERMISSION_DENIED)
        self.assertIsNone(event.result)
        self.assertIsNone(event.session_id)
        self.assertIsNone(event.run_id)
        self.assertNotIn("synthetic", repr(event))

    def test_host_grant_creates_first_draft_and_one_success_audit(self) -> None:
        source = MockIdentitySource(
            {
                "caller": TrustedIdentity(
                    PrincipalKind.USER, "alice", "team", frozenset({"agent.create"})
                ),
                "auditor": TrustedIdentity(
                    PrincipalKind.USER, "auditor", "team", frozenset({"audit.read"})
                ),
            }
        )
        app = Application(MemoryStorage(), RuntimeRegistry(), source)
        self.addCleanup(app.close)
        with self.assertRaises(KeyError):
            app.runtimes.resolve("simulated")
        creator, draft = app.dispatch(
            "caller", "报告助手", lambda ctx, name: (ctx, app.create_agent(name, ctx))
        )
        self.assertTrue(draft.agent_id)
        self.assertEqual(draft.version, 1)
        self.assertIsNone(draft.instructions)
        self.assertIsNone(draft.engine)
        self.assertEqual(draft.resources, ())
        self.assertEqual(creator.permissions, frozenset({"agent.create"}))

        auditor = app.dispatch("auditor", "", lambda ctx, _: ctx)
        (event,) = app.storage.query_audit(auditor)
        self.assertEqual(event.request_id, creator.request_id)
        self.assertEqual(event.target_id, draft.agent_id)
        self.assertEqual(event.action, AuditAction.AGENT_CREATE)
        self.assertEqual(event.result, AuditResult.SUCCESS)
        self.assertNotIn("报告助手", repr(event))

    def test_failed_audit_commit_alerts_and_propagates_the_storage_error(self) -> None:
        storage_error = OSError("synthetic audit outage")

        class FailingCommitStorage(MemoryStorage):
            @contextmanager
            def transaction(self) -> Iterator[Transaction]:
                with super().transaction() as tx:
                    yield tx
                    raise storage_error

        context = CallContext(PrincipalKind.SERVICE, "worker", "team", frozenset(), "request-1")
        service = AgentService(FailingCommitStorage())

        with (
            self.assertLogs("agent_foundry.framework.audit", level="ERROR") as alert,
            self.assertRaises(OSError) as failure,
        ):
            service.create_agent("synthetic name", context)

        self.assertIs(failure.exception, storage_error)
        (message,) = alert.output
        self.assertIn("request-1", message)
        self.assertNotIn("synthetic", message)
