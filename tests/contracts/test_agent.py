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
