"""Run with an isolated SQLite file or the disposable PostgreSQL test container."""

import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from opspilot.diagnosis.models import Window
from opspilot.notifications.contracts import PermanentDeliveryError
from opspilot.notifications.dispatch import Delivery, DeliveryError, Notice, Notifications
from opspilot.sessions import metadata
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

PORT = None
if __name__ == "__main__" and "--postgres-port" in sys.argv:
    index = sys.argv.index("--postgres-port")
    sys.argv.pop(index)
    PORT = int(sys.argv.pop(index))


class OutboxTests(unittest.TestCase):
    def setUp(self):
        if PORT:
            engine = create_engine(f"postgresql+psycopg://postgres@127.0.0.1:{PORT}/queue11_dev")
            schema = f"outbox_test_{uuid4().hex}"
            with engine.begin() as conn:
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            self.engine = engine.execution_options(schema_translate_map={None: schema})
        else:
            folder = self.enterContext(tempfile.TemporaryDirectory())
            self.engine = create_engine(f"sqlite:///{folder}/outbox.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        self.now = 1000.0
        start = datetime(2026, 1, 1, tzinfo=UTC)
        self.notice = Notice(
            diagnosis_id="a",
            phase="started",
            severity="critical",
            window=Window(start=start, end=start + timedelta(minutes=1)),
        )
        self.sent = []
        self.error = None
        self.bot = self.restart()

    def restart(self):
        return Notifications(self.engine, self, "https://test.invalid", clock=lambda: self.now)

    def send(self, key, message_id, card):
        self.sent.append((key, message_id, card.title))
        if self.error:
            raise self.error
        return message_id or "msg-" + key

    def current(self):
        with Session(self.engine) as db:
            return db.get(Delivery, "a")

    def test_upgrade_preserves_pending_message(self):
        from opspilot.migrate import migrate, require_current
        from sqlalchemy import insert

        with self.engine.begin() as conn:
            conn.execute(
                insert(Delivery).values(
                    diagnosis_id="a",
                    initial=self.notice.model_dump_json(),
                    phase="started",
                    recovered=False,
                    pending=True,
                    message_id="original",
                )
            )
            migrate(conn)
            require_current(conn)
        self.assertEqual(self.bot.pending(), ["a"])
        self.assertTrue(self.bot.retry("a"))
        self.assertEqual(self.sent, [("a", "original", "正在排查")])

    def test_recover_missing_ack(self):
        self.assertTrue(self.bot.enqueue(self.notice))
        self.bot = self.restart()
        self.assertEqual(self.bot.pending(), ["a"])

        def reject(mapper, conn, row):
            if not row.pending:
                raise RuntimeError("ack failed")

        event.listen(Delivery, "after_update", reject)
        try:
            with self.assertRaisesRegex(RuntimeError, "ack failed"):
                self.bot.retry("a")
        finally:
            event.remove(Delivery, "after_update", reject)
        self.now += 61
        self.assertTrue(self.restart().retry("a"))
        self.assertEqual(self.sent[0], self.sent[1])
        recovered = self.notice.model_copy(update={"phase": "recovered"})
        self.assertTrue(self.bot.publish(recovered))
        self.assertEqual(self.sent[-1][1], "msg-a")

    def test_inflight_update_and_unrelated_delivery(self):
        entered = threading.Event()
        release = threading.Event()
        original = self.send

        def block(key, message_id, card):
            if key == "a":
                entered.set()
                if not release.wait(5):
                    raise TimeoutError
            return original(key, message_id, card)

        self.send = block
        with ThreadPoolExecutor(2) as worker:
            initial = worker.submit(self.bot.publish, self.notice, sequence=1)
            try:
                self.assertTrue(entered.wait(2))
                recovered = self.notice.model_copy(update={"phase": "recovered"})
                self.assertFalse(
                    worker.submit(self.restart().publish, recovered, sequence=2).result(2)
                )
                other = self.notice.model_copy(update={"diagnosis_id": "b"})
                self.assertTrue(worker.submit(self.bot.publish, other).result(2))
            finally:
                release.set()
            self.assertFalse(initial.result())
        self.assertTrue(self.current().pending)
        self.assertTrue(self.bot.retry("a"))
        self.assertEqual(self.sent[-1], ("a", "msg-a", "已恢复 · 正在排查"))
        self.assertTrue(
            self.bot.publish(self.notice.model_copy(update={"phase": "reactivated"}), sequence=3)
        )
        self.assertFalse(self.bot.publish(recovered, sequence=2))
        self.assertFalse(self.current().recovered)

    def test_expired_patch_arriving_after_newer_patch(self):
        self.assertTrue(self.bot.publish(self.notice))
        entered = threading.Event()
        release = threading.Event()
        original = self.send

        def block(key, message_id, card):
            if card.title.startswith("已恢复"):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError
            return original(key, message_id, card)

        self.send = block
        with ThreadPoolExecutor(1) as worker:
            recovered = self.notice.model_copy(update={"phase": "recovered"})
            old = worker.submit(self.bot.publish, recovered, sequence=2)
            try:
                self.assertTrue(entered.wait(2))
                self.now += 61
                active = self.notice.model_copy(update={"phase": "reactivated"})
                self.assertTrue(self.restart().publish(active, sequence=3))
            finally:
                release.set()
            self.assertFalse(old.result())
        self.assertFalse(self.current().recovered)
        self.assertEqual(self.bot.pending(), ["a"])
        self.assertTrue(self.bot.retry("a"))
        self.assertEqual(self.sent[-1], ("a", "msg-a", "正在排查"))

    def test_bounded_backoff_and_manual_retry(self):
        self.error = DeliveryError("private-marker")
        with self.assertLogs("uvicorn.error.opspilot") as logs:
            self.assertFalse(self.bot.publish(self.notice))
            self.assertFalse(self.bot.retry("a"))
            self.assertNotIn("a", self.bot.pending())
            self.assertFalse(self.bot.retry("a"))
            for _ in range(3):
                self.now += 120
                self.assertFalse(self.restart().retry("a"))
        row = self.current()
        self.assertEqual(row.schedule.attempts, 5)
        self.assertEqual(row.schedule.failure, "exhausted")
        self.assertNotIn("private-marker", str(logs.output))
        self.assertIn("delivery_failed", str(logs.output))
        self.assertFalse(self.bot.retry("a"))
        self.error = None
        self.assertTrue(self.bot.redeliver("a"))
        self.assertFalse(self.current().pending)
        self.assertFalse(self.bot.redeliver("a"))

    def test_permanent_errors_stop_immediately(self):
        self.error = PermanentDeliveryError("unavailable")
        self.assertFalse(self.bot.publish(self.notice))
        self.assertEqual(self.current().schedule.failure, "permanent")
        self.assertEqual(self.bot.pending(), [])
        self.assertFalse(self.bot.retry("a"))
        self.error = None
        self.assertTrue(self.bot.redeliver("a"))
        self.assertEqual(len(self.sent), 2)


if __name__ == "__main__":
    unittest.main()
