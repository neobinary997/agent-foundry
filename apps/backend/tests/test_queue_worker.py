import asyncio
import sys
import unittest
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from opspilot.diagnosis.replay import Replay, Snapshot, replay
from opspilot.queue import DiagnosisQueue, LeaseLost, Settings, metadata
from opspilot.queue.worker import WorkerStore, execute
from sqlalchemy import create_engine

PORT = None

if __name__ == "__main__" and "--postgres-port" in sys.argv:
    index = sys.argv.index("--postgres-port")
    sys.argv.pop(index)
    PORT = int(sys.argv.pop(index))


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime.now(UTC)
        if PORT:
            self.engine = create_engine(
                f"postgresql+psycopg://postgres@127.0.0.1:{PORT}/queue11_dev"
            )
            schema = f"worker_test_{uuid4().hex}"
            with self.engine.begin() as conn:
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            self.engine = self.engine.execution_options(schema_translate_map={None: schema})
        else:
            from tempfile import TemporaryDirectory

            directory = self.enterContext(TemporaryDirectory())
            self.engine = create_engine(f"sqlite:///{directory}/queue.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        self.queue = DiagnosisQueue(self.engine, clock=lambda: self.now)
        self.job = self.queue.enqueue("d", ["evt"])
        metrics = {"requests": 100, "error_rate": 0, "p99_ms": 20}
        delta = timedelta(minutes=1)
        self.pair = Replay(
            baseline=Snapshot(start=self.now - 2 * delta, end=self.now - delta, **metrics),
            incident=Snapshot(start=self.now - delta, end=self.now, **metrics),
        )

    async def diagnose(self, store):
        return await replay(self.pair, diagnosis_id="d", store=store)

    async def test_resume_no_duplicate(self):
        self.now += timedelta(seconds=119)
        self.assertEqual(self.queue.enqueue("d", ["evt"]), self.job)
        first = self.queue.claim("old")
        self.now += timedelta(seconds=20)

        async def interrupt(store):
            await self.diagnose(store)
            raise RuntimeError("stopped before publish")

        with self.assertRaisesRegex(RuntimeError, "before publish"):
            await execute(self.queue, first, interrupt)
        (saved,) = self.queue.jobs("running")
        self.assertEqual(saved.calls_left, 6)
        self.assertEqual(len(saved.progress.evidence), 6)
        self.now += timedelta(seconds=30)
        fresh = DiagnosisQueue(self.engine, clock=lambda: self.now)
        takeover = fresh.claim("new")
        self.assertEqual(takeover.deadline, first.deadline)
        self.assertAlmostEqual(takeover.remaining.total_seconds(), 40, delta=1)

        async def resumed(store):
            checkpoint = await store.load("d")
            self.assertEqual(checkpoint.calls_used, 2)
            self.assertAlmostEqual(checkpoint.elapsed, 20, delta=1)
            with self.assertRaises(LeaseLost):
                await WorkerStore(self.queue, first.owner).save(checkpoint)
            return await self.diagnose(store)

        job = await execute(fresh, takeover, resumed)
        self.assertEqual(job.calls_left, 6)
        self.assertEqual(job.report["diagnosis_id"], "d")
        self.assertEqual(fresh.jobs("completed"), [job])
        self.assertEqual(fresh.enqueue("d", ["evt"]), job)
        self.assertIsNone(fresh.claim("other"))

    async def test_fence_report(self):
        first = self.queue.claim("old")

        async def late(store):
            report = await self.diagnose(store)
            self.now += timedelta(seconds=30)
            self.queue.claim("new")
            return report

        with self.assertRaises(LeaseLost):
            await execute(self.queue, first, late)
        self.assertIsNone(self.queue.get("d").report)

    async def test_interruption_after_tool_reservation(self):
        first = self.queue.claim("old")

        class Interrupt:
            def __init__(self, store):
                self.store = store

            async def load(self, key):
                return await self.store.load(key)

            async def save(self, state):
                await self.store.save(state)
                if state.calls_used == 2 and state.phase == "execute" and not state.results:
                    raise asyncio.CancelledError

        with self.assertRaises(asyncio.CancelledError):
            await execute(self.queue, first, lambda store: self.diagnose(Interrupt(store)))
        self.assertEqual(self.queue.get("d").calls_left, 6)
        self.now += timedelta(seconds=30)
        takeover = self.queue.claim("new")
        job = await execute(self.queue, takeover, self.diagnose)
        self.assertEqual(job.calls_left, 4)
        self.assertEqual(len(job.progress.evidence), 6)

    async def test_renew(self):
        renewed = asyncio.Event()
        loop = asyncio.get_running_loop()

        class ObservedQueue(DiagnosisQueue):
            def heartbeat(self, lease):
                job = super().heartbeat(lease)
                if job.lease_until > first.lease_until:
                    loop.call_soon_threadsafe(renewed.set)
                return job

        queue = ObservedQueue(
            self.engine, Settings(heartbeat_seconds=1, lease_seconds=3), clock=lambda: self.now
        )
        first = queue.claim("live")

        async def wait(store):
            self.now += timedelta(seconds=2)
            async with asyncio.timeout(3):
                await renewed.wait()
            self.assertGreater(queue.get("d").lease_until, first.lease_until)
            self.now += timedelta(seconds=1)
            self.assertIsNone(queue.claim("other"))
            return await self.diagnose(store)

        self.assertEqual((await execute(queue, first, wait)).status, "completed")

    async def test_lost_lease_is_logged_without_worker_or_payload(self):
        from opspilot.diagnosis.investigate import offline
        from opspilot.queue.worker import run_diagnosis

        old = self.queue.claim("private-marker")
        self.now += timedelta(seconds=30)
        self.queue.claim("new")

        async def unexpected(window):
            self.fail("stale worker must not read")

        with self.assertLogs("uvicorn.error.opspilot") as logs:
            await run_diagnosis(self.queue, old, self.pair, offline, unexpected, lambda: None)
        record = logs.records[-1]
        self.assertEqual(
            (record.service, record.diagnosis_id, record.stage, record.error_category),
            ("orders", "d", "worker", "lease_lost"),
        )
        self.assertGreaterEqual(record.duration_ms, 0)
        self.assertNotIn("private-marker", str(logs.output))

    async def test_budget_is_frozen_at_admission(self):
        from opspilot.runtime import Limits

        snapshot = Limits(
            calls=5, seconds=45, deadline_seconds=90, tokens=1200, tool_timeout=2, log_samples=3
        )
        first = DiagnosisQueue(self.engine, Settings(limits=snapshot), clock=lambda: self.now)
        first.enqueue("limited", ["a"], severe=True)
        claimed = self.queue.claim("worker")
        self.assertEqual(claimed.limits, snapshot)
        self.assertEqual(claimed.deadline, self.now + timedelta(seconds=90))
        self.assertEqual(claimed.calls_left, 5)
        self.now += timedelta(seconds=4)
        store = WorkerStore(self.queue, claimed.owner)
        await replay(self.pair, diagnosis_id="limited", store=store)
        saved = await store.load("limited")
        self.assertEqual(saved.limits, snapshot)
        self.assertEqual(saved.calls_used, 2)
        saved.tokens_used = 220
        saved.reserved_tokens = 980
        await store.save(saved)
        self.now += timedelta(seconds=30)
        takeover = self.queue.claim("new")
        self.assertAlmostEqual(takeover.remaining.total_seconds(), 41, delta=1)
        self.assertEqual(takeover.calls_left, 3)
        self.assertEqual(takeover.deadline, claimed.deadline)
        restored = await WorkerStore(self.queue, takeover.owner).load("limited")
        self.assertEqual(restored.limits, snapshot)
        self.assertEqual(restored.calls_used, 2)
        self.assertEqual((restored.tokens_used, restored.reserved_tokens), (220, 980))
        self.assertEqual(self.queue.enqueue("new", ["b"]).limits, Limits())


if __name__ == "__main__":
    unittest.main()
