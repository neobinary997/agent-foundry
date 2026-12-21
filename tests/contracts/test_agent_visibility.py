import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.framework.audit import AuditDecision, AuditEvent, AuditReason, AuditResult
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.interfaces.agents import Agent
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.audit_contract import context


def assert_unpublished[Host](
    case: unittest.TestCase, app: Application[Host], agent_id: str, caller: CallContext
) -> None:
    grant = app.grants.current_grant(caller, agent_id)
    assert grant is not None
    case.assertIn(AgentAction.INVOKE, grant.actions)
    runtime = app.runtimes.resolve("simulated")
    assert isinstance(runtime, SimulatedRuntime)
    before = runtime.call_count
    case.assertNotIn(agent_id, app.list_agents(caller))
    with case.assertRaisesRegex(LookupError, "无正式版本"):
        app.get_agent(agent_id, caller)
    decision, failure = app.storage.query_audit(
        context("audit.read", caller.scope), request_id=caller.request_id
    )
    case.assertNotEqual(decision.audit_id, failure.audit_id)
    case.assertEqual(decision.decision, AuditDecision.ALLOW)
    case.assertEqual(failure.result, AuditResult.FAILURE)
    case.assertEqual(failure.reason_code, "no_release")
    for event in (decision, failure):
        case.assertEqual(event.action, "agent.get")
        case.assertEqual(event.target_id, agent_id)
        case.assertEqual(event.principal_kind, caller.principal_kind)
        case.assertEqual(event.principal_id, caller.principal_id)
        case.assertIsNone(event.run_id)
        case.assertIsNone(event.session_id)
    case.assertEqual(runtime.call_count, before)


class MemoryVisibilityTests(unittest.TestCase):
    backend = StorageBackend.MEMORY

    def setUp(self) -> None:
        path = None
        if self.backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "visibility.sqlite"
        self.app = start(self.backend, sqlite_path=path)
        self.addCleanup(self.app.close)
        self.agent_id = self.app.create_agent("报告助手", context("agent.create")).agent_id
        self.caller = context("viewer")
        self.app.grants.grant(
            context("grant.manage"),
            self.agent_id,
            self.caller.principal_kind,
            self.caller.principal_id,
            frozenset({AgentAction.INVOKE}),
        )

    def test_unpublished_agent_is_hidden_from_an_authorized_caller(self) -> None:
        assert_unpublished(self, self.app, self.agent_id, self.caller)

    def test_invalid_identifier_payload_is_not_audited(self) -> None:
        payload = '{"prompt":"正文"}'
        with self.assertRaises(ValueError):
            self.app.get_agent(payload, self.caller)
        (failure,) = self.app.storage.query_audit(
            context("audit.read"), request_id=self.caller.request_id
        )
        self.assertEqual(failure.reason_code, AuditReason.INVALID_CONFIG)
        self.assertNotIn("正文", repr(failure))

    def test_dangling_pointer_is_not_a_release(self) -> None:
        transaction = self.app.storage.transaction
        dangling = Agent(self.agent_id, "助手", current_release_seq=1)

        @contextmanager
        def corrupted() -> Iterator[Transaction]:
            with (
                transaction() as tx,
                patch.object(tx.agents, "list_agents", return_value=(dangling,)),
                patch.object(tx.agents, "get_agent", return_value=dangling),
            ):
                yield tx

        with patch.object(self.app.storage, "transaction", corrupted):
            self.assertEqual(self.app.list_agents(context("other", "team-b")), ())
            with self.assertRaisesRegex(LookupError, "发布记录不可用"):
                self.app.list_agents(self.caller)
            with self.assertRaisesRegex(LookupError, "发布记录不可用"):
                self.app.get_agent(self.agent_id, self.caller)

    def test_revocation_after_allow_hides_release_state(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def revoke_after_allow() -> Iterator[Transaction]:
            decisions: list[AuditEvent] = []
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    append(event)
                    if event.decision == AuditDecision.ALLOW and event.action == "agent.get":
                        decisions.append(event)

                with patch.object(tx.audit, "append", intercept):
                    yield tx
            if decisions:
                self.app.grants.revoke(
                    context("grant.manage"),
                    self.agent_id,
                    self.caller.principal_kind,
                    self.caller.principal_id,
                )

        with (
            patch.object(self.app.storage, "transaction", revoke_after_allow),
            self.assertRaises(PermissionError),
        ):
            self.app.get_agent(self.agent_id, self.caller)
        decision, failure = self.app.storage.query_audit(
            context("audit.read"), request_id=self.caller.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(failure.reason_code, AuditReason.PERMISSION_DENIED)

    def test_audit_permission_errors_never_become_agent_denials(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def fail_decision() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    if event.decision == decision:
                        raise PermissionError("审计故障")
                    append(event)

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        for decision, caller in (
            (AuditDecision.ALLOW, self.caller),
            (AuditDecision.DENY, replace(context("viewer"), principal_id="other")),
        ):
            with (
                self.subTest(decision=decision),
                patch.object(self.app.storage, "transaction", fail_decision),
                self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
                self.assertRaisesRegex(PermissionError, "审计故障"),
            ):
                self.app.get_agent(self.agent_id, caller)
            (failure,) = self.app.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(failure.result, AuditResult.FAILURE)
            self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)


class SQLiteVisibilityTests(MemoryVisibilityTests):
    backend = StorageBackend.SQLITE
