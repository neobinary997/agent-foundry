"""Run with --postgres-port PORT against a fresh local queue11_dev test DB for PG races."""

import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import psycopg
from opspilot.queue import (
    BudgetExhausted,
    DiagnosisQueue,
    Entry,
    LeaseLost,
    Progress,
    Settings,
    metadata,
)
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

PORT = None
if __name__ == "__main__" and "--postgres-port" in sys.argv:
    position = sys.argv.index("--postgres-port")
    sys.argv.pop(position)
    PORT = int(sys.argv.pop(position))


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, tzinfo=UTC)
        if PORT:
            self.engine = create_engine(
                f"postgresql+psycopg://postgres@127.0.0.1:{PORT}/queue11_dev"
            )
            schema = f"queue_test_{uuid4().hex}"
            with self.engine.begin() as conn:
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            self.engine = self.engine.execution_options(schema_translate_map={None: schema})
        else:
            self.engine = create_engine("sqlite://", poolclass=StaticPool)
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        self.q = self.restart()
        self.saved = Progress(
            completed=("metrics",), evidence=("E1",), validation={"ok": True}, pending=("pool",)
        )

    def restart(self, **kwargs):
        return DiagnosisQueue(self.engine, Settings(**kwargs), clock=lambda: self.now)

    def tick(self, n):
        self.now += timedelta(seconds=n)

    def test_transition_guard_and_report_identity(self):
        job = self.q.enqueue("guard", ["event"])
        with self.assertRaises(ValueError):
            job.transition("completed")
        lease = self.q.claim("worker").owner
        with self.assertRaises(ValueError):
            self.q.finish(lease, {"diagnosis_id": "another"})
        done = self.q.finish(lease, {"diagnosis_id": "guard"})
        for state in ("running", "cancelled", "queued", "handoff"):
            with self.assertRaises(ValueError):
                done.transition(state)
        self.assertIsNone(self.restart().claim("worker"))

    def test_priority(self):
        for key in "abc":
            self.q.enqueue(key, [key])
        a = self.q.claim("w")
        b = self.q.claim("w")
        self.assertIsNone(self.q.claim("w"))
        for key in "xyz":
            self.q.enqueue(key, [key], severe=True)
        x = self.q.claim("w")
        self.assertEqual(x.diagnosis_id, "x")
        self.assertIsNone(self.q.claim("w"))
        for current, expected in [(a, "y"), (b, "z"), (x, "c")]:
            self.q.finish(current.owner, {})
            self.assertEqual(self.q.claim("w").diagnosis_id, expected)

    def test_config(self):
        q = self.restart(concurrency=4, queue_seconds=30)
        for key in "abcd":
            q.enqueue(key, [key])
        for key in "abc":
            self.assertEqual(q.claim("w").diagnosis_id, key)
        self.assertIsNone(q.claim("w"))
        self.tick(30)
        self.assertEqual([j.diagnosis_id for j in q.handoffs()], ["d"])

    def test_wait(self):
        for key in "abc":
            self.q.enqueue(key, ["1", "2"])
        self.q.recover_event("a", "1")
        self.assertEqual(self.q.get("a").status, "queued")
        self.q.recover_event("a", "2")
        self.tick(90)
        q = self.restart()
        self.assertEqual(q.get("a").status, "cancelled")
        self.assertEqual(len(q.get("a").events), 2)
        self.assertEqual(q.get("b").queue_deadline - self.now, timedelta(seconds=30))
        self.tick(29)
        job = q.claim("new")
        self.assertEqual(job.diagnosis_id, "b")
        self.assertEqual(job.remaining, timedelta(seconds=60))
        self.assertEqual(job.deadline - self.now, timedelta(seconds=120))
        self.tick(1)
        self.assertIsNone(q.claim("new"))
        self.assertEqual([j.diagnosis_id for j in q.handoffs()], ["c"])
        self.assertEqual(q.get("b").status, "running")

    def test_takeover(self):
        self.q.enqueue("a", ["1"])
        job = self.q.claim("old")
        self.tick(10)
        self.assertEqual(job.heartbeat_at, self.now)
        self.q.heartbeat(job.owner)
        self.q.checkpoint(job.owner, self.saved)
        self.tick(20)
        self.assertIsNone(self.q.claim("new"))
        self.tick(10)
        q = self.restart()
        second = q.claim("new")
        self.assertEqual(second.progress, self.saved)
        for stale in (
            job.owner,
            job.owner.model_copy(update={"worker": "new"}),
            second.owner.model_copy(update={"worker": "old"}),
        ):
            for operation, args in [
                (q.heartbeat, ()),
                (q.reserve_call, ()),
                (q.checkpoint, (self.saved,)),
                (q.finish, ({"late": True},)),
            ]:
                with self.assertRaises(LeaseLost):
                    operation(stale, *args)
        q.finish(second.owner, {"ok": True})
        self.assertIsNone(self.restart().claim("other"))
        self.assertEqual(q.get("a").report, {"ok": True})

    def test_continuous_failure(self):
        q = self.restart(lease_seconds=9, heartbeat_seconds=3)
        q.enqueue("a", ["1"])
        job = q.claim("worker")
        self.assertEqual(job.heartbeat_at - self.now, timedelta(seconds=3))
        q.checkpoint(job.owner, self.saved)
        for count in (1, 2):
            q.reserve_call(job.owner)
            q.reserve_call(job.owner)
            self.tick(9)
            previous = job
            job = q.claim("worker")
            self.assertEqual(job.takeovers, count)
            self.assertEqual(job.deadline, previous.deadline)
            self.assertEqual(job.calls_left, 8 - 2 * count)
        self.tick(9)
        self.assertIsNone(q.claim("other"))
        (handoff,) = q.handoffs()
        self.assertEqual(handoff.handoff_reason, "takeover_limit")
        self.assertEqual(handoff.progress, self.saved)

    def test_investigation_budget(self):
        self.q.enqueue("a", ["1"])
        job = self.q.claim("w")
        for _ in range(5):
            self.tick(10)
            job = self.q.heartbeat(job.owner)
        self.tick(10)
        with self.assertRaises(LeaseLost):
            self.q.reserve_call(job.owner)
        # No subsequent queue read should be needed to persist this notification.
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalar(select(Entry.status)), "handoff")
        self.assertEqual(self.q.handoffs()[0].handoff_reason, "time_exhausted")

    def test_late_poll(self):
        self.q.enqueue("a", ["1"])
        job = self.q.claim("old")
        for _ in range(4):
            self.tick(10)
            self.q.heartbeat(job.owner)
        self.tick(31)
        self.assertIsNone(self.restart().claim("new"))
        self.assertEqual(self.q.handoffs()[0].handoff_reason, "time_exhausted")

    def test_update_queued(self):
        self.q.enqueue("ordinary", ["other"])
        initial = self.q.enqueue("a", ["1"])
        self.tick(20)
        self.q.update_queued("a", ["1", "2"], severe=True)
        updated = self.q.recover_event("a", "1")
        self.assertEqual(updated.status, "queued")
        self.assertEqual(updated.queue_deadline, initial.queue_deadline)
        self.assertEqual(self.q.claim("w").diagnosis_id, "a")
        self.assertEqual(self.q.update_queued("a", [], severe=False).status, "running")
        cancelled = self.q.update_queued("ordinary", [], severe=False)
        self.assertEqual(cancelled.status, "cancelled")
        self.assertEqual(cancelled.events["other"], self.now)

    def test_recovery_budget(self):
        self.q.enqueue("a", ["1"])
        job = self.q.claim("old")
        self.tick(20)
        self.q.heartbeat(job.owner)
        for _ in range(3):
            self.q.reserve_call(job.owner)
        self.tick(30)
        job = self.restart().claim("new")
        self.assertEqual(job.remaining, timedelta(seconds=40))
        self.assertEqual(job.calls_left, 5)
        for _ in range(5):
            self.q.reserve_call(job.owner)
        with self.assertRaises(BudgetExhausted):
            self.q.reserve_call(job.owner)
        for _ in range(3):
            self.tick(10)
            self.q.heartbeat(job.owner)
        self.tick(10)
        self.assertEqual(self.q.get("a").status, "handoff")

    def test_hard_deadline(self):
        self.q.enqueue("a", ["1"])
        job = self.q.claim("old")
        self.q.checkpoint(job.owner, self.saved)
        self.tick(120)
        self.assertIsNone(self.restart().claim("other"))
        self.assertEqual(self.q.handoffs()[0].progress, self.saved)

    def test_notification(self):
        self.q.enqueue("expired", ["1"])
        self.tick(120)
        if PORT:
            with psycopg.connect(
                host="127.0.0.1", port=PORT, dbname="queue11_dev", user="postgres", autocommit=True
            ) as listener:
                listener.execute("LISTEN opspilot_handoff")
                self.assertIsNone(self.q.claim("w"))
                notifications = list(listener.notifies(timeout=2, stop_after=1))
                self.assertEqual([n.payload for n in notifications], ["expired"])
            # Also exercise PostgreSQL clock_timestamp without an injected clock.
            real = DiagnosisQueue(self.engine).enqueue("live", ["2"])
            self.assertEqual(real.queue_deadline - real.queued_at, timedelta(seconds=120))
        self.assertEqual([j.diagnosis_id for j in self.restart().handoffs()], ["expired"])

    def test_claim_race(self):
        self.q.enqueue("a", ["1"])
        if PORT:
            barrier = Barrier(2)

            def claim(worker):
                barrier.wait(timeout=5)
                return self.restart().claim(worker)

            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = list(pool.map(claim, ["a", "b"]))
        else:
            jobs = [self.q.claim("a"), self.restart().claim("b")]
        self.assertEqual(sum(job is not None for job in jobs), 1)


if __name__ == "__main__":
    unittest.main()
