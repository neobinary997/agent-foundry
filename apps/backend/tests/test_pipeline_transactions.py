"""Inject failures after SQL writes, before commit, against isolated SQLite or PostgreSQL."""

import asyncio
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

from opspilot import queue
from opspilot.alerts import Alert
from opspilot.alerts.pipeline import Coordinator, Pipeline, Timeline
from opspilot.evidence.models import Snapshot
from opspilot.notifications.contracts import PermanentDeliveryError
from opspilot.notifications.dispatch import Delivery, DeliveryError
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

    async def start_notice(self):
        # Stop at the committed start event so diagnosis completion cannot race delivery.
        await self.pipe.receive([self.alert])
        self.assertIsNotNone(await asyncio.to_thread(self.pipe.coordinator.claim, "alerts"))

    async def test_notice_permanent_failure(self):
        await self.start_notice()
        with patch.object(self, "send", side_effect=PermanentDeliveryError("unavailable")) as send:
            await self.pipe.deliver()
            await self.pipe.deliver()
        send.assert_called_once()
        self.assertEqual(self.pipe.notify.pending(), [])
        self.assertIsNone(self.pipe.journal.next_notice())
        self.assertNotIn("pending:started", self.actions())
        self.assertIn("notification_failed:started", self.actions())

    async def test_notice_retry_becomes_permanent(self):
        await self.start_notice()
        errors = [DeliveryError("offline"), PermanentDeliveryError("unavailable")]
        with patch.object(self, "send", side_effect=errors) as send:
            await self.pipe.deliver()
            await self.pipe.deliver()
            await self.pipe.deliver()
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.actions().count("pending:started"), 1)
        self.assertEqual(self.actions().count("notification_failed:started"), 1)

    async def test_notice_retry_exhaustion(self):
        await self.start_notice()
        self.pipe.notify.clock = lambda: self.now.timestamp()
        with patch.object(self, "send", side_effect=DeliveryError("offline")) as send:
            for _ in range(6):
                await self.pipe.deliver()
                self.now += timedelta(seconds=120)
        self.assertEqual(send.call_count, 5)
        self.assertEqual(self.actions().count("pending:started"), 1)
        self.assertEqual(self.actions().count("notification_exhausted:started"), 1)

    async def test_notice_replayed_after_send_before_ack(self):
        await self.start_notice()
        sequence, notice = self.pipe.journal.next_notice()
        self.pipe.notify.publish(notice, sequence=sequence)
        self.restart()
        await self.pipe.deliver()
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.pipe.journal.next_notice())
        self.assertNotIn("pending:started", self.actions())
        self.assertEqual(self.actions().count("notification:started"), 1)

    async def test_notice_duplicate_consumer_during_send(self):
        await self.start_notice()
        first = self.pipe
        self.restart()
        entered, release = threading.Event(), threading.Event()

        def block(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError
            raise PermanentDeliveryError("offline")

        with patch.object(self, "send", side_effect=block) as send:
            task = asyncio.create_task(first.deliver())
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                await self.pipe.deliver()
            finally:
                release.set()
                await task
        send.assert_called_once()
        self.assertIsNone(self.pipe.journal.next_notice())
        self.assertEqual(self.actions().count("notification_failed:started"), 1)

    async def test_notice_confirmation_rolls_back_with_timeline(self):
        await self.start_notice()
        self.pipe.notify.clock = lambda: self.now.timestamp()
        with patch.object(self, "send", side_effect=DeliveryError("offline")):
            await self.pipe.deliver()

        with patch.object(self, "send", side_effect=PermanentDeliveryError("offline")):
            with self.reject_write(Timeline, "before_insert"):
                await self.pipe.deliver()
            with Session(self.engine) as db:
                self.assertTrue(db.scalar(select(Delivery)).pending)
            self.now += timedelta(seconds=61)
            self.restart()
            self.pipe.notify.clock = lambda: self.now.timestamp()
            await self.pipe.deliver()
        self.assertEqual(self.actions().count("notification_failed:started"), 1)
        self.assertEqual(self.pipe.notify.pending(), [])

    async def test_notice_recovered_retry_keeps_event_after_restart(self):
        await self.start_notice()
        await self.pipe.deliver()
        self.now += timedelta(seconds=1)
        await self.pipe.receive([self.alert.model_copy(update={"resolved": self.now})])
        with patch.object(self, "send", side_effect=DeliveryError("offline")):
            await self.pipe.deliver()
        self.restart()
        with patch.object(self, "send", side_effect=PermanentDeliveryError("offline")):
            await self.pipe.deliver()
        self.assertIn("pending:recovered", self.actions())
        self.assertIn("notification_failed:recovered", self.actions())
        self.assertNotIn("notification_failed:started", self.actions())

    async def test_manual_and_alerts_share_capacity_and_order(self):
        from opspilot.diagnosis.replay import replay
        from opspilot.evidence.models import Replay
        from opspilot.sessions import Identity, SessionService, Start

        entered, resume = asyncio.Event(), asyncio.Event()

        async def blocked(pair, *, diagnosis_id, store):
            entered.set()
            await resume.wait()
            return await replay(pair, diagnosis_id=diagnosis_id, store=store)

        for i in range(3):
            self.queue.enqueue(str(i), ["event"], severe=i == 2)
        jobs = [self.queue.claim("alerts") for _ in range(3)]
        self.assertTrue(jobs[0].severe)
        service = SessionService(self.engine, blocked, queue=self.queue)
        user = Identity("user", "web", frozenset({"orders"}))

        def window(offset):
            start = self.now + timedelta(minutes=offset)
            return Snapshot(
                start=start, end=start + timedelta(minutes=1), requests=200, error_rate=0, p99_ms=10
            )

        data = Start(
            service="orders",
            request_id="manual",
            event_id="a",
            pair=Replay(baseline=window(-1), incident=window(0)),
        )
        request = asyncio.create_task(service.start(data, user))
        async with asyncio.timeout(5):
            while not (waiting := self.queue.jobs("queued")):
                if request.done():
                    request.result()
                await asyncio.sleep(0.02)
            self.assertFalse(entered.is_set())
            key = waiting[0].diagnosis_id
            self.queue.enqueue("later", ["event"])
            self.queue.finish(jobs[1].owner, {})
            self.assertIsNone(self.queue.claim("alerts"))
            await entered.wait()
            with Session(self.engine) as db:
                self.assertIsNotNone(db.get(Diagnosis, key, with_for_update={"nowait": True}))
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request
            resume.set()
            await asyncio.gather(*service.tasks.values())
            self.assertIsNotNone(service.get_record(key, user).report)
            self.assertEqual((await service.start(data, user)).diagnosis_id, key)
            self.assertEqual(self.queue.claim("alerts").diagnosis_id, "later")

    async def test_resolution_between_claim_and_start(self):
        await self.pipe.receive([self.alert])
        job = self.queue.claim("lost")
        resolved = self.alert.model_copy(update={"resolved": self.now})
        await asyncio.to_thread(self.pipe.coordinator.accept, [resolved])
        await self.pipe.tick()
        self.assertEqual(self.actions().count("started"), 1)
        with Session(self.engine) as db:
            self.assertIsNotNone(db.get(Diagnosis, job.diagnosis_id))
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1].title, "已恢复 · 正在排查")

    async def test_queue_insert_failure_preserves_schedule_intent(self):
        with self.reject_write(queue.Entry, "after_insert"):
            await self.pipe.receive([self.alert])
        self.assertEqual(self.queue.jobs(), [])
        self.restart()
        await self.pipe.receive([])
        self.assertEqual(len(self.queue.jobs()), 1)
        self.assertEqual(self.actions().count("enqueue"), 1)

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
        from opspilot.api.sessions import create_app
        from opspilot.queue.worker import WorkerStore
        from opspilot.sessions import Identity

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

    async def test_migration_preserves_legacy_records_and_budget(self):
        import json

        import sqlalchemy as sa
        from opspilot.diagnosis.replay import replay
        from opspilot.evidence.models import Replay, Report
        from opspilot.migrations.runner import migrate, require_current
        from opspilot.runtime import Limits, State, Task
        from opspilot.storage import Checkpoint, Conversation, DatabaseStore

        empty = sa.create_engine("sqlite://")
        self.addCleanup(empty.dispose)
        with empty.begin() as conn:
            migrate(conn)
            require_current(conn)
            self.assertTrue(
                (set(metadata.tables) | set(queue.metadata.tables))
                <= set(sa.inspect(conn).get_table_names())
            )
        pair = Replay.model_validate(
            {
                "baseline": {
                    "start": self.now - timedelta(minutes=2),
                    "end": self.now - timedelta(minutes=1),
                },
                "incident": {"start": self.now - timedelta(minutes=1), "end": self.now},
            }
        )
        report = await replay(pair, diagnosis_id="old")

        def legacy(data):
            if isinstance(data, dict):
                return {k: legacy(v) for k, v in data.items() if k != "format_version"}
            if isinstance(data, list):
                return [legacy(v) for v in data]
            return data

        state = State(
            task=Task(
                diagnosis_id="old",
                objective="test",
                service="orders",
                start=pair.incident.start,
                end=self.now,
            ),
            limits=Limits(calls=5),
            calls_used=3,
            deadline=self.now + timedelta(minutes=1),
        )
        with Session(self.engine) as db, db.begin():
            db.add(Conversation(id="old", subject="a", service="orders"))
            db.flush()
            db.add(
                Diagnosis(
                    id="old",
                    subject="a",
                    session_id="old",
                    request_id="a",
                    entry="web",
                    event_id="old",
                    pair=json.dumps(legacy(pair.model_dump(mode="json"))),
                    report=json.dumps(legacy(report.model_dump(mode="json"))),
                )
            )
            db.add(
                Checkpoint(
                    diagnosis_id="old", state=json.dumps(legacy(state.model_dump(mode="json")))
                )
            )
        for target in ("head", "0001", "head"):
            with self.engine.begin() as conn:
                migrate(conn, target)
                if target == "head":
                    require_current(conn)
                else:
                    with self.assertRaises(RuntimeError):
                        require_current(conn)
            with Session(self.engine) as db:
                self.assertEqual(
                    Report.model_validate_json(db.get(Diagnosis, "old").report), report
                )
            self.assertEqual(await DatabaseStore(self.engine).load("old"), state)

    async def test_foreign_legacy_checkpoint_is_a_conflict(self):
        from opspilot.runtime import Limits, State, Task
        from opspilot.storage import Checkpoint, Conflict, DatabaseStore

        state = State(
            task=Task(
                diagnosis_id="other",
                service="orders",
                objective="test",
                start=self.now - timedelta(minutes=1),
                end=self.now,
            ),
            limits=Limits(),
            deadline=self.now + timedelta(minutes=1),
        )
        with Session(self.engine) as db, db.begin():
            db.add(Checkpoint(diagnosis_id="old", state=state.model_dump_json()))
        with self.assertRaises(Conflict):
            await DatabaseStore(self.engine).load("old")

    async def test_incompatible_checkpoint_handoff(self):
        self.queue.enqueue("bad", ["a"])
        self.queue.claim("old")
        with Session(self.engine) as db, db.begin():
            row = db.scalar(select(queue.Entry))
            row.payload = {**row.payload, "runtime_checkpoint": '{"format_version":99}'}
        self.now += timedelta(seconds=31)
        self.assertIsNone(self.queue.claim("new"))
        self.assertEqual(self.queue.get("bad").handoff_reason, "incompatible_checkpoint")

    async def test_empty_schema_and_baseline_drift(self):
        import sqlalchemy as sa
        from opspilot.migrations.runner import migrate, require_current

        def isolated():
            if PORT:
                schema = f"migration_{uuid4().hex}"
                with self.engine.begin() as conn:
                    conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                return self.engine.execution_options(schema_translate_map={None: schema})
            engine = sa.create_engine("sqlite://")
            self.addCleanup(engine.dispose)
            return engine

        empty = isolated()
        with empty.begin() as conn:
            migrate(conn)
            migrate(conn)
            require_current(conn)
            for table in (*metadata.sorted_tables, *queue.metadata.sorted_tables):
                self.assertIsNone(conn.execute(table.select().limit(1)).first())
        drift = isolated()
        with drift.begin() as conn:
            sa.Table(
                "diagnoses", sa.MetaData(), sa.Column("id", sa.String, primary_key=True)
            ).create(conn)
        with self.assertRaisesRegex(RuntimeError, "baseline"), drift.begin() as conn:
            migrate(conn)
        with self.assertRaises(RuntimeError), drift.begin() as conn:
            require_current(conn)

    async def test_stale_coordinators_preserve_each_other(self):
        first = self.pipe
        self.restart()
        second = self.pipe
        await first.receive([self.alert])
        other = self.alert.model_copy(
            update={"fingerprint": "b", "start": self.now - timedelta(minutes=15)}
        )
        await second.receive([other])
        self.restart()
        await self.pipe.tick()
        await asyncio.gather(*self.pipe.tasks)
        await self.pipe.tick()
        self.assertEqual(len(self.queue.jobs("completed")), 2)
        self.assertEqual(self.actions().count("started"), 2)

    async def test_simultaneous_delivery_of_one_event(self):
        first = self.pipe
        self.restart()
        await asyncio.gather(first.receive([self.alert]), self.pipe.receive([self.alert]))
        self.restart()
        await self.pipe.receive([self.alert])
        self.assertEqual(len(self.queue.jobs()), 1)
        self.assertEqual(self.actions().count("firing"), 1)

    async def test_legacy_snapshot_import_and_rollback(self):
        from opspilot.alerts.lifecycle import Investigation
        from opspilot.alerts.storage import EventRow, Intent, LegacyCoordinator, Member, Saved
        from opspilot.evidence.models import Replay
        from opspilot.migrations.runner import migrate

        job = Investigation("orders", "latency", self.now, self.now, None, phase="queued")
        window = Replay.model_validate(
            {
                "baseline": {
                    "start": self.now - timedelta(minutes=2),
                    "end": self.now - timedelta(minutes=1),
                },
                "incident": {"start": self.now - timedelta(minutes=1), "end": self.now},
            }
        )
        saved = Saved(
            jobs=[job],
            members={job.id: [self.alert]},
            alerts=[(self.alert, job.id)],
            windows={job.id: window},
            dirty=["orphan"],
        )
        with Session(self.engine) as db, db.begin():
            db.add(LegacyCoordinator(id=1, payload=saved.model_dump_json()))
        with self.assertRaises(ValueError), self.engine.begin() as conn:
            migrate(conn)
        saved.dirty = [job.id]
        with Session(self.engine) as db, db.begin():
            self.assertIsNone(db.scalar(select(Coordinator)))
            db.get(LegacyCoordinator, 1).payload = saved.model_dump_json()
        with self.engine.begin() as conn:
            migrate(conn)
        with Session(self.engine) as db:
            self.assertEqual(db.scalar(select(Coordinator.key)), job.id)
            self.assertEqual(db.scalar(select(Intent.key)), job.id)
            self.assertEqual(db.scalar(select(Member.event)), db.scalar(select(EventRow.key)))
            self.assertEqual(db.scalar(select(EventRow.owner)), job.id)
            self.assertEqual(db.get(LegacyCoordinator, 1).payload, saved.model_dump_json())
        self.restart()
        await self.pipe.receive([self.alert])
        self.assertEqual([j.diagnosis_id for j in self.queue.jobs()], [job.id])


if __name__ == "__main__":
    unittest.main()
