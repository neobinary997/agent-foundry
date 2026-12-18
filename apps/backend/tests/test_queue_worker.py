import asyncio
import sys
import unittest
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from opspilot.diagnosis.investigate import investigate
from opspilot.diagnosis.models import Replay, Snapshot
from opspilot.diagnosis.replay import replay
from opspilot.queue import DiagnosisQueue, Entry, LeaseLost, Settings, metadata
from opspilot.queue.worker import WorkerStore, execute, recover_report
from opspilot.runtime import Call, Limits, Observation, Result, State, Task
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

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

    async def test_live_sources_share_target_and_windows(self):
        from opspilot.catalog import Catalog, Service, Target
        from opspilot.diagnosis.investigate import offline
        from opspilot.queue.worker import manual_runner, run_diagnosis, run_manual

        target = Target(service="billing", environment="test", instance="billing-1")
        catalog = Catalog(entries=(Service(target=target, receiver="finance"),))
        pair = self.pair.model_copy(update={"target": target})
        windows = []
        collected = []

        async def load(window):
            windows.append((window.target, window.start, window.end))
            return pair.baseline if window.start == pair.baseline.start else pair.incident

        job = self.queue.claim("alerts")
        await run_diagnosis(
            self.queue,
            job,
            pair,
            offline,
            load,
            lambda: collected.append("collect"),
            catalog=catalog,
        )
        expected = [(pair.target, row.start, row.end) for row in (pair.baseline, pair.incident)]
        self.assertEqual(self.queue.get(job.diagnosis_id).status, "completed")
        self.assertCountEqual(windows, expected)
        self.assertEqual(collected, ["collect"])
        for live in (True, False):
            windows.clear()
            key = f"manual-{live}"
            self.queue.enqueue(key, ["event"], manual=True)
            job = self.queue.claim("manual", manual=True)
            run = manual_runner(catalog, live, load, offline, None, None)
            done = await run_manual(self.queue, job, pair, run)
            self.assertEqual(done.status, "completed")
            self.assertCountEqual(windows, expected if live else [])

    def snapshot(self, key="d"):
        return State(
            task=Task(
                diagnosis_id=key,
                service="orders",
                objective="test",
                start=self.pair.incident.start,
                end=self.pair.incident.end,
            ),
            limits=Limits(),
            deadline=self.now + timedelta(seconds=120),
        )

    def corrupt(self, data):
        with Session(self.engine) as db, db.begin():
            row = db.query(Entry).filter_by(diagnosis_id="d").one()
            row.payload = {**row.payload, "runtime_checkpoint": data}

    async def test_deadline_with_unreadable_checkpoint(self):
        job = self.queue.claim("old")
        self.corrupt("{")
        self.now = job.deadline
        expired = self.queue.get("d")
        self.assertEqual(expired.handoff_reason, "deadline")
        report = await recover_report(expired, self.pair)
        self.assertEqual(report.stop_reason, "incompatible_checkpoint")
        self.assertEqual(report.evidence, [])

    async def test_foreign_checkpoint_never_reaches_report(self):
        job = self.queue.claim("old")
        job.handoff_reason = "time_exhausted"
        window = self.snapshot()
        window.task = window.task.model_copy(
            update={"start": window.task.start - timedelta(seconds=1)}
        )
        target = self.snapshot()
        target.task = target.task.model_copy(update={"service": "other"})
        for state in (self.snapshot("other"), window, target):
            job.runtime_checkpoint = state.model_dump_json()
            report = await recover_report(job, self.pair)
            self.assertEqual(report.diagnosis_id, "d")
            self.assertEqual(report.stop_reason, "incompatible_checkpoint")
            self.assertEqual(report.evidence, [])

    async def test_incompatible_task_stops_before_collecting(self):
        job = self.queue.claim("worker")
        self.corrupt(self.snapshot().model_dump_json())

        async def run(store):
            return await investigate(self.pair, diagnosis_id="d", store=store)

        done = await execute(self.queue, job, run)
        self.assertEqual(done.handoff_reason, "incompatible_checkpoint")
        self.assertEqual(done.calls_left, job.calls_left)
        self.assertIsNone(self.queue.claim("another"))

    async def test_incompatible_observation_in_report(self):
        job = self.queue.claim("worker")
        state = self.snapshot()
        state.history.append(
            Result(
                id="1",
                name="metrics",
                status="success",
                observation=Observation(summary="test", data={"check": "incident"}),
            )
        )
        job.runtime_checkpoint = state.model_dump_json()
        job.handoff_reason = "deadline"
        report = await recover_report(job, self.pair)
        self.assertEqual(report.stop_reason, "incompatible_checkpoint")
        self.assertEqual(report.evidence, [])

    async def test_valid_checkpoint_keeps_deadline_report(self):
        job = self.queue.claim("worker")
        job.runtime_checkpoint = self.snapshot().model_dump_json()
        job.handoff_reason = "deadline"
        report = await recover_report(job, self.pair)
        self.assertEqual(report.stop_reason, "deadline_exceeded")
        self.assertEqual(report.execution_status, "timeout")

    async def test_imported_checkpoint_keeps_frozen_budget(self):
        state = self.snapshot("old")
        state.limits = Limits(calls=4, seconds=15, tokens=300, log_samples=3)
        state.calls_used = 3
        state.elapsed = 10
        state.tokens_used = 120
        state.reserved_tokens = 180
        job = self.queue.enqueue("old", ["a"], severe=True, checkpoint=state.model_dump_json())
        self.assertEqual(job.calls_left, 1)
        self.assertEqual(job.remaining, timedelta(seconds=5))
        claimed = self.queue.claim("new")
        saved = self.queue.load_checkpoint(claimed.owner)
        self.assertEqual(saved.limits, state.limits)
        self.assertEqual(saved.tokens_used + saved.reserved_tokens, saved.limits.tokens)

    async def test_incomplete_evaluation_cannot_resume(self):
        state = self.snapshot("partial")
        state.phase = "evaluate"
        state.plan = (Call(id="missing", name="metrics", arguments={}),)
        job = self.queue.enqueue("partial", ["a"], checkpoint=state.model_dump_json())
        self.assertEqual(job.handoff_reason, "incompatible_checkpoint")

    async def test_invalid_metric_in_checkpoint_cannot_break_recovery(self):
        job = self.queue.claim("worker")
        state = self.snapshot()
        item = {
            "diagnosis_id": "d",
            "evidence_id": "incident",
            "source": "metrics",
            "phase": "incident",
            "window": self.pair.incident.model_dump(mode="json"),
            "instance": None,
            "status": "success",
            "summary": "test",
            "values": {"requests": -1},
        }
        job.handoff_reason = "deadline"
        for bad in (
            item,
            {**item, "values": {"requests": 100}, "phase": "baseline"},
            {
                **item,
                "values": {"requests": 100},
                "window": self.pair.baseline.model_dump(mode="json"),
            },
        ):
            with self.subTest(item=bad):
                state.history = [
                    Result(
                        id="1",
                        name="metrics",
                        status="success",
                        observation=Observation(
                            summary="test", data={"check": "incident", "item": bad}
                        ),
                    )
                ]
                job.runtime_checkpoint = state.model_dump_json()
                report = await recover_report(job, self.pair)
                self.assertEqual(report.stop_reason, "incompatible_checkpoint")
                self.assertEqual(report.evidence, [])

    async def test_incompatible_admission(self):
        naive = self.snapshot("d2")
        naive.deadline = self.now.replace(tzinfo=None)
        negative = self.snapshot("negative")
        negative.calls_used = -1
        for key, data in (
            ("negative", negative.model_dump_json()),
            ("empty", ""),
            ("other", self.snapshot().model_dump_json()),
            ("d2", naive.model_dump_json()),
        ):
            with self.subTest(key=key):
                job = self.queue.enqueue(key, ["event"], checkpoint=data)
                self.assertEqual(job.handoff_reason, "incompatible_checkpoint")

    async def test_stale_lease_cannot_reject_new_owner_checkpoint(self):
        old = self.queue.claim("old")
        self.now += timedelta(seconds=31)
        new = self.queue.claim("new")
        with self.assertRaises(LeaseLost):
            self.queue.reject_checkpoint(old.owner)
        self.assertEqual(self.queue.get("d"), new)

    async def test_bad_snapshot_in_tool_session_stops_worker(self):
        job = self.queue.claim("worker")
        self.corrupt("{")

        async def run(store):
            return await investigate(self.pair, diagnosis_id="d", store=store)

        with self.assertRaises(LeaseLost):
            await execute(self.queue, job, run)
        self.assertEqual(self.queue.get("d").handoff_reason, "incompatible_checkpoint")

    async def test_bad_checkpoint_during_lease_commits_handoff(self):
        lease = self.queue.claim("worker").owner
        self.corrupt(self.snapshot("other").model_dump_json())
        with self.assertRaises(LeaseLost):
            self.queue.load_checkpoint(lease)
        self.assertEqual(self.queue.get("d").handoff_reason, "incompatible_checkpoint")

    async def test_save_does_not_overwrite_corruption(self):
        lease = self.queue.claim("worker").owner
        self.corrupt("")
        with self.assertRaises(LeaseLost):
            self.queue.save_checkpoint(lease, self.snapshot())
        job = self.queue.get("d")
        self.assertEqual(job.handoff_reason, "incompatible_checkpoint")
        self.assertEqual(job.runtime_checkpoint, "")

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
