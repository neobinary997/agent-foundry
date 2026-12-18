"""Inject failures after SQL writes, before commit, against isolated SQLite or PostgreSQL."""

import asyncio
import sys
import tempfile
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from opspilot import queue
from opspilot.alerts import Alert
from opspilot.alerts.pipeline import Coordinator, Pipeline, Timeline
from opspilot.diagnosis.replay import Snapshot
from opspilot.notifications.dispatch import Delivery
from opspilot.sessions import metadata
from opspilot.sessions.storage import Diagnosis
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

PORT = None

if __name__ == "__main__" and "--postgres-port" in sys.argv:
    index = sys.argv.index("--postgres-port")
    sys.argv.pop(index)
    PORT = int(sys.argv.pop(index))


class InjectedFailure(Exception):
    pass


class TransactionTests(unittest.IsolatedAsyncioTestCase):
    @contextmanager
    def reject_write(self, model, operation):
        def fail(*args):
            raise InjectedFailure

        event.listen(model, operation, fail)
        try:
            with self.assertRaises(InjectedFailure):
                yield
        finally:
            event.remove(model, operation, fail)

    def setUp(self):
        if PORT:
            engine = create_engine(f"postgresql+psycopg://postgres@127.0.0.1:{PORT}/queue11_dev")
            schema = f"pipeline_test_{uuid4().hex}"
            with engine.begin() as conn:
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            self.engine = engine.execution_options(schema_translate_map={None: schema})
        else:
            directory = self.enterContext(tempfile.TemporaryDirectory())
            self.engine = create_engine(f"sqlite:///{directory}/alerts.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        queue.metadata.create_all(self.engine)
        self.now = datetime(2026, 12, 18, tzinfo=UTC)
        self.alert = Alert(
            source="test",
            fingerprint="a",
            start=self.now,
            service="orders",
            severity="critical",
            kind="pool",
        )
        self.sent = []
        self.reads = []
        self.restart()
        self.addAsyncCleanup(self.interrupt)

    def restart(self):
        self.queue = queue.DiagnosisQueue(self.engine, clock=lambda: self.now)
        self.pipe = Pipeline(
            self.engine,
            self,
            base_url="https://test.invalid",
            subject="test",
            queue=self.queue,
            clock=lambda: self.now,
            loader=self.load,
        )

    async def interrupt(self):
        for task in self.pipe.tasks:
            task.cancel()
        await asyncio.gather(*self.pipe.tasks, return_exceptions=True)

    def send(self, key, message_id, card):
        self.sent.append(card)
        return message_id or key

    async def load(self, window):
        self.reads.append(window)
        return Snapshot(start=window.start, end=window.end, requests=120, error_rate=0, p99_ms=20)

    def actions(self):
        with Session(self.engine) as db:
            return list(db.scalars(select(Timeline.action).order_by(Timeline.sequence)))

    async def test_rejected_alert_can_be_received_again(self):
        with self.reject_write(Coordinator, "after_insert"):
            await self.pipe.receive([self.alert])
        self.assertFalse(self.queue.jobs())
        await self.pipe.receive([self.alert])
        self.restart()
        self.assertEqual(self.actions(), ["firing", "enqueue"])
        self.assertEqual(len(self.queue.jobs("queued")), 1)

    async def test_after_claim_repeated_alert_and_restart(self):
        await self.pipe.receive([self.alert])
        claimed = self.queue.claim("interrupted")
        with self.reject_write(Diagnosis, "after_insert"):
            await self.pipe.receive([self.alert])
        await self.pipe.receive([self.alert])
        self.restart()
        with Session(self.engine) as db:
            self.assertIsNotNone(db.get(Diagnosis, claimed.diagnosis_id))
        self.now += timedelta(seconds=31)
        await self.pipe.tick()
        await asyncio.gather(*self.pipe.tasks)
        await self.pipe.tick()
        await self.pipe.deliver()
        self.assertEqual(self.actions().count("started"), 1)
        self.assertEqual(len(self.queue.jobs("completed")), 1)
        self.assertEqual(len(self.reads), 2)
        self.assertEqual([card.title for card in self.sent], ["正在排查", "诊断完成"])

    async def test_rejected_start_never_sends_a_card(self):
        await self.pipe.receive([self.alert])
        with self.reject_write(Coordinator, "after_update"):
            await self.pipe.tick()
        await self.pipe.deliver()
        self.assertFalse(self.sent)
        await self.pipe.tick()
        await self.pipe.deliver()
        self.assertEqual([card.title for card in self.sent], ["正在排查"])
        self.assertEqual(self.actions().count("started"), 1)

    async def test_report_can_be_reconciled_after_rollback(self):
        await self.pipe.receive([self.alert])
        await self.pipe.tick()
        await asyncio.gather(*self.pipe.tasks)
        with self.reject_write(Diagnosis, "after_update"):
            await self.pipe.tick()
        await self.pipe.tick()
        self.restart()
        (job,) = self.queue.jobs("completed")
        with Session(self.engine) as db:
            self.assertIsNotNone(db.get(Diagnosis, job.diagnosis_id).report)
        await self.pipe.deliver()
        self.assertEqual([card.title for card in self.sent], ["正在排查", "诊断完成"])
        self.assertEqual(len(self.reads), 2)

    async def test_recovery_intent_requires_committed_resolution(self):
        await self.pipe.receive([self.alert])
        self.queue.claim("interrupted")
        await self.pipe.tick()
        await self.pipe.deliver()
        resolved = self.alert.model_copy(update={"resolved": self.now})
        with self.reject_write(Coordinator, "after_update"):
            await self.pipe.receive([resolved])
        await self.pipe.deliver()
        self.assertEqual(len(self.sent), 1)
        await self.pipe.receive([resolved])
        self.restart()
        await self.pipe.deliver()
        self.assertEqual(self.actions().count("recover"), 1)
        self.assertEqual(self.sent[-1].title, "已恢复 · 正在排查")

    async def test_delivery_write_failure_preserves_intent(self):
        await self.pipe.receive([self.alert])
        self.queue.claim("interrupted")
        await self.pipe.tick()
        with self.reject_write(Delivery, "after_insert"):
            await self.pipe.deliver()
        self.assertFalse(self.sent)
        self.restart()
        await self.pipe.deliver()
        self.assertEqual([card.title for card in self.sent], ["正在排查"])

    async def test_slow_query_leaves_event_loop_free(self):
        import threading

        import httpx
        from opspilot.queue.worker import WorkerStore
        from opspilot.sessions import Identity, create_app

        self.queue.enqueue("heartbeat", ["other"])
        job = self.queue.claim("worker")
        self.now += timedelta(seconds=1)
        app = create_app(self.engine, {"test": Identity("alice", "web", frozenset({"orders"}))})
        store = WorkerStore(self.queue, job.owner)

        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()
        threads = []

        def slow(conn, cursor, statement, params, context, many):
            threads.append(threading.get_ident())
            if len(threads) == 1:
                loop.call_soon_threadsafe(entered.set)
                release.wait(4)

        event.listen(self.engine, "before_cursor_execute", slow)
        self.addCleanup(event.remove, self.engine, "before_cursor_execute", slow)
        pending = asyncio.create_task(self.pipe.receive([self.alert]))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            async with (
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="https://test"
                ) as client,
                asyncio.timeout(2),
            ):
                response, renewed = await asyncio.gather(
                    client.get("/diagnoses/missing", headers={"Authorization": "Bearer test"}),
                    store.transact(lambda: self.queue.heartbeat(job.owner)),
                )
            self.assertEqual(response.status_code, 404)
            self.assertGreater(renewed.lease_until, job.lease_until)
            self.assertFalse(pending.done())
            self.assertNotIn(threading.get_ident(), threads)
        finally:
            release.set()
            await pending
        self.assertNotIn(threading.get_ident(), threads)


if __name__ == "__main__":
    unittest.main()
