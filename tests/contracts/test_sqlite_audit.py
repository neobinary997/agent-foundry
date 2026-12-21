import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditResult
from agent_foundry.framework.authorization import CallContext, PrincipalKind
from agent_foundry.storage.memory import MemoryStorage
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import audit_contract
from tests.contracts.audit_contract import context, denial


class SQLiteAuditContract(audit_contract.AuditStorageContract):
    def create_storage(self) -> SQLiteStorage:
        directory = self.enterContext(TemporaryDirectory())
        storage = SQLiteStorage(Path(directory) / "audit.sqlite")
        self.addCleanup(storage.close)
        return storage


class SQLiteAuditLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory())) / "audit.sqlite"

    def test_reopen_preserves_the_same_committed_batch_as_memory(self) -> None:
        rejected, rolled_back = denial(), denial()
        service = CallContext(
            PrincipalKind.SERVICE,
            rejected.principal_id,
            rejected.scope,
            frozenset({"synthetic-private"}),
            "service-request",
        )
        result = AuditEvent(
            service,
            action=AuditAction.AGENT_CREATE,
            target_id="agent-1",
            result=AuditResult.UNKNOWN,
            session_id="session-1",
            run_id="run-1",
        )
        with closing(MemoryStorage()) as memory, closing(SQLiteStorage(self.path)) as sqlite:
            for backend in (memory, sqlite):
                with backend.transaction() as tx:
                    tx.audit.append(rejected)
                    tx.audit.append(result)
                with self.assertRaisesRegex(RuntimeError, "rollback"), backend.transaction() as tx:
                    tx.audit.append(rolled_back)
                    raise RuntimeError("rollback")
                self.assertEqual(backend.query_audit(context("audit.read")), (rejected, result))
            with self.assertRaises(PermissionError):
                sqlite.query_audit(service, request_id='{"body":"synthetic-body"}')

        with closing(SQLiteStorage(self.path)) as reopened:
            for event, expected in ((rejected, (rejected,)), (rolled_back, ())):
                records = reopened.query_audit(context("audit.read"), request_id=event.request_id)
                self.assertEqual(records, expected)
            saved, denied = reopened.query_audit(
                context("audit.read"), request_id=service.request_id
            )
            self.assertEqual(saved, result)
            self.assertEqual(denied.request_id, service.request_id)
            self.assertIsNone(denied.run_id)
            self.assertIsNone(denied.session_id)
            self.assertEqual(denied.target_id, "audit_logs")
        self.assertNotIn(b"synthetic-", self.path.read_bytes())
