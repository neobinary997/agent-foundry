import unittest

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.authorization import AgentAction
from tests.contracts.audit_contract import context


class DraftApplicationTests(unittest.TestCase):
    def test_application_saves_without_publishing(self) -> None:
        app = start(StorageBackend.MEMORY)
        self.addCleanup(app.close)
        draft = app.create_agent("助手", context("agent.create"))
        editor = context("editor")
        app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            editor.principal_kind,
            editor.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        saved = app.save_draft(draft, {"engine": "simulated"}, editor)
        with app.storage.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertIsNone(agent.current_release_seq)
            self.assertIsNone(agent.active_plan_id)
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 2), saved)
