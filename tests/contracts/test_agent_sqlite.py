import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.framework.agents import AgentService
from agent_foundry.framework.audit import AuditReason, AuditResult
from agent_foundry.framework.interfaces.agents import Draft
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import agent_contract
from tests.contracts.audit_contract import context


class SQLiteAgentContract(agent_contract.AgentCreationContract):
    def create_storage(self) -> SQLiteStorage:
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "agents.sqlite"
        return SQLiteStorage(self.path)

    def test_reopen_preserves_versioned_drafts(self) -> None:
        draft = self.service.create_agent("报告助手", context("agent.create"))
        second = Draft(draft.agent_id, 2, "整理报告", "test-engine")
        with self.storage.transaction() as tx:
            tx.agents.append_draft(second)
        self.storage.close()
        reopened = SQLiteStorage(self.path)
        self.addCleanup(reopened.close)
        with reopened.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertEqual(agent.name, "报告助手")
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 1), draft)
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 2), second)
            self.assertIsNone(tx.agents.get_draft(draft.agent_id, 3))
        self.assertEqual(len(reopened.query_audit(context("audit.read"))), 1)

    def test_sqlite_creation_faults_leave_only_failure_audit_after_reopen(self) -> None:
        self.storage.close()
        for code, operation in (
            (sqlite3.SQLITE_INSERT, "agent_versions"),
            (sqlite3.SQLITE_INSERT, "audit_logs"),
            (sqlite3.SQLITE_TRANSACTION, "COMMIT"),
        ):
            with self.subTest(operation=operation):
                self.check_sqlite_failure(code, operation)

    def check_sqlite_failure(self, code: int, operation: str) -> None:
        injected = False

        def authorize(action: int, name: str | None, *_: str | None) -> int:
            nonlocal injected
            if not injected and action == code and name == operation:
                injected = True
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        # 拒绝 SQLite 自己的语句，尤其是离开事务上下文后才触发的 COMMIT。
        db = sqlite3.connect(self.path, isolation_level=None, cached_statements=0)
        with patch("sqlite3.connect", return_value=db):
            storage = SQLiteStorage(self.path)
        self.addCleanup(storage.close)
        creator = context("agent.create")
        db.set_authorizer(authorize)
        with self.assertRaises(sqlite3.DatabaseError) as caught:
            AgentService(storage).create_agent("报告助手", creator)
        self.assertTrue(injected)
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_AUTH)
        storage.close()

        reopened = SQLiteStorage(self.path)
        self.addCleanup(reopened.close)
        (failure,) = reopened.query_audit(context("audit.read"), request_id=creator.request_id)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)
        with reopened.transaction() as tx:
            self.assertIsNone(tx.agents.get_agent(failure.target_id))
            self.assertIsNone(tx.agents.get_draft(failure.target_id, 1))
        recovered = AgentService(reopened).create_agent("报告助手", context("agent.create"))
        with reopened.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(recovered.agent_id, 1), recovered)
        reopened.close()
