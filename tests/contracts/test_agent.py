from unittest.mock import patch
from uuid import UUID, uuid4

from agent_foundry.framework.audit import AuditResult
from agent_foundry.storage.memory import MemoryStorage
from tests.contracts import agent_contract
from tests.contracts.audit_contract import context


class MemoryAgentCreationContract(agent_contract.AgentCreationContract):
    def create_storage(self) -> MemoryStorage:
        return MemoryStorage()

    def test_only_one_agent_draft_and_success_event_are_added(self) -> None:
        storage = self.storage
        assert isinstance(storage, MemoryStorage)
        existing = self.service.create_agent("已有助手", context("agent.create"))
        before = storage._definitions.copy()
        audit_ids = set(storage._events)

        draft = self.service.create_agent("报告助手", context("agent.create"))

        self.assertEqual(storage._definitions.keys() - before.keys(), {draft.agent_id})
        self.assertEqual(storage._definitions[existing.agent_id], before[existing.agent_id])
        self.assertEqual(storage._definitions[draft.agent_id].drafts, (draft,))
        (event_id,) = storage._events.keys() - audit_ids
        self.assertEqual(storage._events[event_id].target_id, draft.agent_id)
        self.assertEqual(storage._events[event_id].result, AuditResult.SUCCESS)
        self.assertFalse(storage._providers)

    def test_duplicate_success_audit_id_fails_at_memory_commit(self) -> None:
        storage = self.storage
        assert isinstance(storage, MemoryStorage)
        original_creator = context("agent.create")
        self.service.create_agent("已有助手", original_creator)
        (existing,) = self.storage.query_audit(
            context("audit.read"), request_id=original_creator.request_id
        )
        definitions = storage._definitions.copy()
        events = storage._events.copy()
        creator = context("agent.create")
        with (
            patch(
                "agent_foundry.framework.audit.events.uuid4",
                side_effect=[UUID(hex=existing.audit_id), uuid4()],
            ),
            self.assertRaisesRegex(ValueError, "审计 ID 重复"),
        ):
            self.service.create_agent("报告助手", creator)
        self.assertEqual(storage._definitions, definitions)
        (new_id,) = storage._events.keys() - events.keys()
        self.assertEqual({key: storage._events[key] for key in events}, events)
        (failure,) = self.storage.query_audit(context("audit.read"), request_id=creator.request_id)
        self.assertEqual(failure.audit_id, new_id)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        recovered = self.service.create_agent("报告助手", context("agent.create"))
        with self.storage.transaction() as tx:
            self.assertIsNone(tx.agents.get_agent(failure.target_id))
            self.assertIsNone(tx.agents.get_draft(failure.target_id, 1))
            self.assertEqual(tx.agents.get_draft(recovered.agent_id, 1), recovered)
