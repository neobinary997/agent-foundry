import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.interfaces.storage import Storage
from agent_foundry.storage.memory import MemoryStorage
from tests.contracts import audit_contract
from tests.contracts.audit_contract import context, denial


class MemoryAuditContract(audit_contract.AuditStorageContract):
    def create_storage(self) -> Storage:
        return MemoryStorage()


class MemoryAuditLifecycleTests(unittest.TestCase):
    def test_uncommitted_event_is_invisible_to_another_request(self) -> None:
        storage = MemoryStorage()
        event = denial()
        with storage.transaction() as tx:
            tx.audit.append(event)
            self.assertEqual(storage.query_audit(context("audit.read")), ())

    def test_concurrent_transactions_cannot_overwrite_each_other(self) -> None:
        storage = MemoryStorage()
        ready = Barrier(2, timeout=5)
        first, second = denial(), denial()

        def record(event: AuditEvent) -> None:
            with storage.transaction() as tx:
                tx.audit.append(event)
                ready.wait()

        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(record, (first, second)))
        self.assertCountEqual(storage.query_audit(context("audit.read")), (first, second))

    def test_new_instance_starts_empty(self) -> None:
        storage = MemoryStorage()
        event = denial()
        with storage.transaction() as tx:
            tx.audit.append(event)
        self.assertEqual(storage.query_audit(context("audit.read")), (event,))
        del storage
        self.assertEqual(MemoryStorage().query_audit(context("audit.read")), ())
