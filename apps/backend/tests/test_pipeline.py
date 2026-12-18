"""Controlled Alertmanager-to-report tests; real SQL transactions and Runtime, no network."""

import asyncio
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
from opspilot import queue
from opspilot.alerts import Alert
from opspilot.alerts.pipeline import Pipeline, Timeline, create_app
from opspilot.diagnosis.models import Snapshot
from opspilot.notifications.contracts import PermanentDeliveryError
from opspilot.notifications.dispatch import Delivery, DeliveryError
from opspilot.sessions import Identity, metadata
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

START = datetime(2026, 12, 18, tzinfo=UTC)


def alert(key="a", kind="latency", level="warning"):
    return Alert(
        source="lab-alertmanager",
        fingerprint=key,
        start=START,
        kind=kind,
        service="orders",
        severity=level,
    )


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = create_engine(f"sqlite:///{directory.name}/active.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        queue.metadata.create_all(self.engine)
        self.now = START
        self.sent = []
        self.fail_send = False
        self.reads = []
        self.restart()
        self.addAsyncCleanup(self.interrupt)

    def restart(self, concurrency=3):
        clock = self.clock
        self.queue = queue.DiagnosisQueue(
            self.engine, queue.Settings(concurrency=concurrency), clock=clock
        )
        self.pipe = Pipeline(
            self.engine,
            self,
            base_url="https://test",
            subject="oncall",
            queue=self.queue,
            clock=clock,
            loader=self.load,
        )

    def clock(self):
        return self.now

    def advance(self, n):
        self.now += timedelta(seconds=n)

    def resolve(self, item):
        return item.model_copy(update={"resolved": self.now})

    def send(self, key, message_id, card):
        if self.fail_send:
            raise DeliveryError("offline")
        self.sent.append((key, message_id, card))
        return message_id or f"msg-{key}"

    async def load(self, window):
        self.reads.append(window)
        return Snapshot(start=window.start, end=window.end, requests=120, error_rate=0, p99_ms=20)

    async def interrupt(self):
        for task in self.pipe.tasks:
            task.cancel()
        await asyncio.gather(*self.pipe.tasks, return_exceptions=True)

    async def finish(self):
        await asyncio.gather(*self.pipe.tasks)
        await self.pipe.tick()
        await self.pipe.deliver()

    def actions(self):
        with Session(self.engine) as db:
            return list(db.scalars(select(Timeline.action).order_by(Timeline.sequence)))

    def api(self):
        users = {
            "reader": Identity("oncall", "web", frozenset({"orders"})),
            "outsider": Identity("other", "web", frozenset({"orders"})),
        }
        app = create_app(self.pipe, "source", users)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test")

    async def test_notice_permanent_failure(self):
        await self.pipe.receive([alert(level="critical")])
        await self.pipe.tick()
        with patch.object(self, "send", side_effect=PermanentDeliveryError("unavailable")) as send:
            await self.pipe.deliver()
            await self.pipe.deliver()
        send.assert_called_once()
        self.assertEqual(self.pipe.notify.pending(), [])
        self.assertIsNone(self.pipe.journal.next_notice())
        self.assertNotIn("pending:started", self.actions())
        self.assertIn("notification_failed:started", self.actions())

    async def test_notice_retry_becomes_permanent(self):
        await self.pipe.receive([alert(level="critical")])
        await self.pipe.tick()
        errors = [DeliveryError("offline"), PermanentDeliveryError("unavailable")]
        with patch.object(self, "send", side_effect=errors) as send:
            await self.pipe.deliver()
            await self.pipe.deliver()
            await self.pipe.deliver()
        self.assertEqual(send.call_count, 2)
        self.assertEqual(self.actions().count("pending:started"), 1)
        self.assertEqual(self.actions().count("notification_failed:started"), 1)

    async def test_notice_retry_exhaustion(self):
        await self.pipe.receive([alert(level="critical")])
        await self.pipe.tick()
        self.pipe.notify.clock = lambda: self.now.timestamp()
        with patch.object(self, "send", side_effect=DeliveryError("offline")) as send:
            for _ in range(6):
                await self.pipe.deliver()
                self.advance(120)
        self.assertEqual(send.call_count, 5)
        self.assertEqual(self.actions().count("pending:started"), 1)
        self.assertEqual(self.actions().count("notification_exhausted:started"), 1)

    async def test_notice_replayed_after_send_before_ack(self):
        await self.pipe.receive([alert(level="critical")])
        await self.pipe.tick()
        sequence, notice = self.pipe.journal.next_notice()
        self.pipe.notify.publish(notice, sequence=sequence)
        await self.interrupt()
        self.restart()
        await self.pipe.deliver()
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.pipe.journal.next_notice())
        self.assertNotIn("pending:started", self.actions())
        self.assertEqual(self.actions().count("notification:started"), 1)

    async def test_notice_duplicate_consumer_during_send(self):
        await self.pipe.receive([alert(level="critical")])
        await self.pipe.tick()
        await self.interrupt()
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
        await self.pipe.receive([alert(level="critical")])
        await self.pipe.tick()
        await self.interrupt()
        self.pipe.notify.clock = lambda: self.now.timestamp()
        self.fail_send = True
        await self.pipe.deliver()

        def reject(mapper, conn, row):
            if row.action.startswith("notification_failed:"):
                raise RuntimeError("timeline unavailable")

        with patch.object(self, "send", side_effect=PermanentDeliveryError("offline")):
            event.listen(Timeline, "before_insert", reject)
            try:
                with self.assertRaisesRegex(RuntimeError, "timeline unavailable"):
                    await self.pipe.deliver()
            finally:
                event.remove(Timeline, "before_insert", reject)
            with Session(self.engine) as db:
                self.assertTrue(db.scalar(select(Delivery)).pending)
            self.advance(61)
            self.restart()
            self.pipe.notify.clock = lambda: self.now.timestamp()
            await self.pipe.deliver()
        self.assertEqual(self.actions().count("notification_failed:started"), 1)
        self.assertEqual(self.pipe.notify.pending(), [])

    async def test_notice_recovered_retry_keeps_event_after_restart(self):
        item = alert(level="critical")
        await self.pipe.receive([item])
        await self.pipe.tick()
        await self.pipe.deliver()
        self.advance(1)
        await self.pipe.receive([self.resolve(item)])
        self.fail_send = True
        await self.pipe.deliver()
        await self.interrupt()
        self.restart()
        with patch.object(self, "send", side_effect=PermanentDeliveryError("offline")):
            await self.pipe.deliver()
        self.assertIn("pending:recovered", self.actions())
        self.assertIn("notification_failed:recovered", self.actions())
        self.assertNotIn("notification_failed:started", self.actions())

    async def test_routed_batch_and_aggregation(self):
        def event(key, kind, service="orders"):
            return {
                "labels": {"alertname": kind, "severity": "warning", "service": service},
                "startsAt": START.isoformat(),
                "fingerprint": key,
                "status": "firing",
            }

        batch = {
            "version": "4",
            "receiver": "orders-oncall",
            "alerts": [
                event("a", "latency"),
                event("a", "latency"),
                event("b", "pool"),
                event("unknown", "unmatched"),
                event("ignored", "latency", "foreign"),
            ],
        }
        async with self.api() as api:
            url = "/webhooks/alertmanager"
            self.assertEqual((await api.post(url, json=batch)).status_code, 401)
            api.headers["Authorization"] = "Bearer source"
            self.assertEqual(
                (await api.post(url, json={**batch, "receiver": "wrong"})).status_code, 403
            )
            self.assertEqual((await api.post(url, json=batch)).status_code, 202)
        self.advance(29)
        await self.pipe.tick()
        self.assertFalse(self.queue.jobs())
        self.restart()
        self.advance(1)
        await self.pipe.tick()
        (job,) = self.queue.jobs()
        self.assertEqual(len(job.events), 2)
        await self.finish()
        self.assertEqual(len(self.reads), 2)
        self.assertEqual(self.actions().count("started"), 1)

    async def test_queue_cancel_and_timeout(self):
        self.restart(concurrency=1)
        a, b = alert(), alert("b")
        await self.pipe.receive([a, b])
        self.advance(30)
        await self.pipe.tick()
        await self.pipe.receive([self.resolve(a)])
        await self.pipe.tick()
        (job,) = self.queue.jobs("queued")
        self.assertEqual(list(job.events.values()).count(None), 1)
        await self.pipe.receive([self.resolve(b)])
        await self.pipe.tick()
        self.assertEqual(self.queue.get(job.diagnosis_id).status, "cancelled")
        await self.pipe.receive([alert("c")])
        self.advance(30)
        await self.pipe.tick()
        self.advance(120)
        self.restart()
        await self.pipe.tick()
        await self.pipe.deliver()
        self.assertEqual(self.queue.handoffs()[0].handoff_reason, "queue_timeout")
        self.assertEqual([c.title for _, _, c in self.sent], ["排队超时"])
        self.assertFalse(self.reads)

        await self.pipe.receive([alert("c", level="critical")])
        self.assertEqual(len(self.queue.jobs("queued")), 1)

    async def test_resolved_after_claim_before_started(self):
        a = alert(level="critical")
        await self.pipe.receive([a])
        self.assertIsNotNone(self.queue.claim("lost"))
        self.restart()
        self.advance(31)
        await self.pipe.receive([self.resolve(a)])
        await self.pipe.tick()
        await self.finish()
        self.assertEqual(self.actions().count("started"), 1)
        self.assertEqual(len(self.queue.jobs("completed")), 1)

    async def test_recovery_delivery_retry_and_access(self):
        a = alert(level="critical")
        await self.pipe.receive([a])
        await self.pipe.tick()
        await self.pipe.deliver()
        self.advance(1)
        await self.pipe.receive([self.resolve(a)])
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1][2].title, "已恢复 · 正在排查")
        self.fail_send = True
        await self.finish()
        self.assertIn("pending:finished", self.actions())
        before = list(self.reads)
        self.restart()
        self.fail_send = False
        await self.pipe.tick()
        await self.pipe.deliver()
        key, message_id, card = self.sent[-1]
        self.assertEqual(message_id, f"msg-{key}")
        self.assertEqual(card.title, "已恢复 · 诊断完成")
        self.assertEqual(self.reads, before)
        self.assertEqual(self.actions().count("started"), 1)
        async with self.api() as api:
            self.assertEqual((await api.get(card.url)).status_code, 401)
            api.headers["Authorization"] = "Bearer outsider"
            self.assertEqual((await api.get(card.url)).status_code, 404)
            api.headers["Authorization"] = "Bearer reader"
            page = await api.get(card.url)
            self.assertEqual(page.status_code, 200)
            self.assertIn("incident.p99_ms", page.text)
            self.assertIn(key, page.text)
            self.assertEqual((await api.post(card.url)).status_code, 405)

    async def test_cooldown_restores_original_events(self):
        a, b = alert(), alert("b", "pool", "critical")
        await self.pipe.receive([a, b])
        await self.pipe.tick()
        await self.finish()
        self.restart()
        self.advance(5)
        await self.pipe.receive([self.resolve(a), alert("c", "pool", "critical")])
        await self.pipe.tick()
        await self.pipe.deliver()
        self.assertIn("reuse", self.actions())
        self.assertEqual(len(self.queue.jobs()), 1)
        self.assertNotIn("已恢复", self.sent[-1][2].title)
        await self.pipe.receive([self.resolve(b)])
        await self.pipe.deliver()
        self.assertNotIn("已恢复", self.sent[-1][2].title)
        await self.pipe.receive([self.resolve(alert("c", "pool", "critical"))])
        await self.pipe.deliver()
        self.assertIn("已恢复", self.sent[-1][2].title)

    async def test_reused_report_reopens_recovered_card(self):
        model = AsyncMock(wraps=self.pipe.model)
        self.pipe.model = model
        first = alert(level="critical")
        await self.pipe.receive([first])
        await self.pipe.tick()
        await self.finish()
        original = self.sent[-1]
        calls = model.await_count
        self.assertGreater(calls, 0)

        self.advance(5)
        await self.pipe.receive([self.resolve(first)])
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1][2].title, "已恢复 · 诊断完成")

        second = alert("second")
        late = alert("late")
        await self.pipe.receive([self.resolve(late), late, second, second, self.resolve(first)])
        self.fail_send = True
        await self.pipe.deliver()
        self.restart()
        self.pipe.model = model
        self.fail_send = False
        await self.pipe.tick()
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1], original)
        self.assertEqual(self.actions().count("reuse"), 1)
        self.assertEqual(model.await_count, calls)
        self.assertEqual(len(self.queue.jobs()), 1)

        await self.pipe.receive([self.resolve(second), first, second])
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1][2].title, "已恢复 · 诊断完成")
        self.assertEqual(len(self.sent), 5)

    async def test_supplement_reopens_running_card(self):
        resume = asyncio.Event()

        async def paused(window):
            await resume.wait()
            return await self.load(window)

        self.pipe.loader = paused
        first = alert(level="critical")
        await self.pipe.receive([first])
        await self.pipe.tick()
        await self.pipe.receive([self.resolve(first)])
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1][2].title, "已恢复 · 正在排查")
        await self.pipe.receive([alert("second")])
        await self.pipe.deliver()
        self.assertEqual(self.sent[-1][2].title, "正在排查")
        resume.set()
        await self.finish()
        self.assertEqual(self.sent[-1][2].title, "诊断完成")

    async def test_worker_restart(self):
        a = alert(level="critical")
        await self.pipe.receive([self.resolve(alert("old")), alert("old"), a])
        await self.pipe.tick()
        await self.interrupt()
        (job,) = self.queue.jobs("running")
        self.assertEqual(len(job.events), 1)
        self.restart()
        self.advance(29)
        await self.pipe.tick()
        self.assertFalse(self.pipe.tasks)
        self.advance(1)
        await self.pipe.tick()
        await self.finish()
        (done,) = self.queue.jobs("completed")
        self.assertEqual(done.diagnosis_id, job.diagnosis_id)
        self.assertEqual(done.takeovers, 1)
        self.assertEqual(done.deadline, job.deadline)
        self.assertEqual(self.actions().count("takeover"), 1)
        self.assertEqual(self.actions().count("started"), 1)

    async def test_critical_bypasses_ordinary_wait_and_survives_restart(self):
        self.restart(concurrency=1)
        await self.pipe.receive([alert()])
        self.advance(30)
        await self.pipe.tick()
        (ordinary,) = self.queue.jobs("queued")
        urgent = alert("urgent", level="critical").model_copy(
            update={"start": START - timedelta(minutes=10)}
        )
        await self.pipe.receive([urgent])
        self.restart(concurrency=1)
        await self.pipe.tick()
        (active,) = self.queue.jobs("running")
        self.assertTrue(active.severe)
        self.assertEqual(self.queue.jobs("queued"), [ordinary])
        await self.finish()
        self.assertEqual(self.sent[0][0], active.diagnosis_id)
        self.assertEqual(self.queue.get(ordinary.diagnosis_id).status, "queued")
