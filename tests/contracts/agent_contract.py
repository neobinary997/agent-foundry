import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch

from agent_foundry.framework.agents import AgentCreationDenied, AgentService
from agent_foundry.framework.audit import AuditDecision, AuditReason, AuditResult
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from tests.contracts.audit_contract import context


class AgentCreationContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.addCleanup(self.storage.close)
        self.service = AgentService(self.storage)

    def test_denial_then_authorized_creation_of_the_same_name(self) -> None:
        name = "报告助手"
        caller = context("history.read")
        with self.assertRaises(AgentCreationDenied):
            self.service.create_agent(name, caller)
        creator = context("agent.create")
        draft = self.service.create_agent(name, creator)
        with self.storage.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertEqual(agent.name, name)
            self.assertEqual(agent.agent_id, draft.agent_id)
            self.assertIsNone(agent.active_plan_id)
            self.assertIsNone(agent.current_release_seq)
            self.assertEqual(tx.agents.get_draft(agent.agent_id, 1), draft)
            self.assertIsNone(tx.agents.get_draft(agent.agent_id, 2))
        denied, success = self.storage.query_audit(context("audit.read"))
        self.assertEqual(denied.request_id, caller.request_id)
        self.assertEqual(denied.decision, AuditDecision.DENY)
        self.assertEqual(success.request_id, creator.request_id)
        self.assertEqual(success.result, AuditResult.SUCCESS)
        self.assertEqual(success.target_id, draft.agent_id)

    def test_blank_name_fails_without_a_success_record(self) -> None:
        creator = context("agent.create")
        with self.assertRaises(ValueError):
            self.service.create_agent("  ", creator)
        (failure,) = self.storage.query_audit(context("audit.read"))
        self.assertEqual(failure.request_id, creator.request_id)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        self.assertEqual(failure.reason_code, AuditReason.INVALID_CONFIG)

    def test_creation_is_not_visible_if_the_transaction_fails(self) -> None:
        transaction = self.storage.transaction
        creator = context("agent.create")
        fail_next = True

        @contextmanager
        def interrupt_first_commit() -> Iterator[Transaction]:
            nonlocal fail_next
            with transaction() as tx:
                yield tx
                if fail_next:
                    fail_next = False
                    raise OSError("合成提交故障")

        with (
            patch.object(self.storage, "transaction", interrupt_first_commit),
            self.assertRaisesRegex(OSError, "合成提交故障"),
        ):
            self.service.create_agent("报告助手", creator)
        (failure,) = self.storage.query_audit(context("audit.read"), request_id=creator.request_id)
        self.assertEqual(failure.request_id, creator.request_id)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)
        self.assertNotEqual(failure.target_id, "agents")
        with self.storage.transaction() as tx:
            self.assertIsNone(tx.agents.get_agent(failure.target_id))
            self.assertIsNone(tx.agents.get_draft(failure.target_id, 1))
