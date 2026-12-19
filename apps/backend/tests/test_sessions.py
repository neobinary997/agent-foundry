import asyncio
import tempfile
import unittest

import httpx
from opspilot.api.sessions import create_app
from opspilot.diagnosis.replay import replay
from opspilot.sessions import Identity, metadata
from opspilot.sessions.storage import Diagnosis
from sqlalchemy import create_engine, select


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = create_engine(f"sqlite:///{directory.name}/sessions.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        orders = frozenset({"orders"})
        self.identities = {
            "web": Identity("alice", "web", orders),
            "chat": Identity("alice", "chat", orders),
            "other": Identity("bob", "chat", orders),
            "restricted": Identity("alice", "test", frozenset()),
        }
        metrics = {"requests": 100, "error_rate": 0, "p99_ms": 20}
        self.data = {
            "request_id": "first",
            "event_id": "alarm",
            "service": "orders",
            "pair": {
                "baseline": {
                    "start": "2026-01-01T00:00:00Z",
                    "end": "2026-01-01T00:01:00Z",
                    **metrics,
                },
                "incident": {
                    "start": "2026-01-01T00:01:00Z",
                    "end": "2026-01-01T00:02:00Z",
                    **metrics,
                },
            },
        }
        self.ids = []

    async def run_report(self, pair, *, diagnosis_id, store):
        self.ids.append(diagnosis_id)
        return await replay(pair, diagnosis_id=diagnosis_id, store=store)

    def client(self, diagnose=None):
        app = create_app(self.engine, self.identities, diagnose or self.run_report)
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", headers=self.auth("web")
        )

    def auth(self, token):
        return {"Authorization": f"Bearer {token}"}

    async def test_question_reaches_worker_and_participates_in_idempotency(self):
        async with self.client() as api:
            data = {**self.data, "question": "为什么服务变慢了？"}
            response = await api.post("/diagnoses", json=data)
            self.assertEqual(response.json()["pair"]["question"], data["question"])
            other = await api.post("/diagnoses", json={**data, "question": "有哪些异常？"})
            self.assertEqual(other.status_code, 409)

    async def test_history(self):
        async with self.client() as api:
            original = (await api.post("/diagnoses", json=self.data)).json()
            key = original["diagnosis_id"]
            self.assertEqual(len(original["report"]["evidence"]), 6)
        async with self.client() as api:
            api.headers.update(self.auth("chat"))
            self.assertEqual((await api.post("/diagnoses", json=self.data)).json(), original)
            self.assertEqual(self.ids, [key])
            conflict = await api.post("/diagnoses", json={**self.data, "event_id": "changed"})
            self.assertEqual(conflict.status_code, 409)
            path = f"/diagnoses/{key}"
            for _ in range(2):
                question = await api.post(
                    path + "/questions", json={"request_id": "q", "question": "为何？"}
                )
                self.assertEqual(question.json(), {**original, "questions": ["为何？"]})
            retry = (
                await api.post(path + "/retry", json={**self.data, "request_id": "second"})
            ).json()
            self.assertNotEqual(retry["diagnosis_id"], key)
            self.assertEqual(retry["session_id"], original["session_id"])
            self.assertEqual(retry["parent_id"], key)
            self.assertEqual((await api.get(path)).json(), question.json())

    async def test_redacted_replay_and_reordered_retry(self):
        row = self.data["pair"]["incident"]
        row["events"] = [
            {
                "event": "slow_sql",
                "sql": "raw-query",
                "params": ["raw-param"],
                "target": {"nested": "raw-param"},
                "ms": 600,
            }
        ]
        row["acquire"] = {"mean_ms": 5, "count": 100}
        async with self.client() as api:
            response = await api.post("/diagnoses", json=self.data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json()["pair"]["incident"]["events"], [{"event": "slow_sql", "ms": 600}]
            )
            with self.engine.connect() as db:
                stored = db.scalar(select(Diagnosis.pair))
                self.assertNotIn("raw-query", stored)
                self.assertNotIn("raw-param", stored)
            row["acquire"] = {"count": 100, "mean_ms": 5}
            retry = await api.post("/diagnoses", json=self.data, headers=self.auth("chat"))
            self.assertEqual(retry.json(), response.json())
            self.assertEqual(len(self.ids), 1)

    async def test_denied(self):
        async with self.client() as api:
            key = (await api.post("/diagnoses", json=self.data)).json()["diagnosis_id"]
            path = f"/diagnoses/{key}"
            for token in ("restricted", "other"):
                headers = self.auth(token)
                self.assertEqual((await api.get(path, headers=headers)).status_code, 404)
                follow = await api.post(
                    path + "/questions", json={"request_id": "q", "question": "?"}, headers=headers
                )
                self.assertEqual(follow.status_code, 404)
                retry = await api.post(path + "/retry", json=self.data, headers=headers)
                self.assertIn(retry.status_code, (403, 404))
            for token, status in [("unknown", 401), ("restricted", 403)]:
                self.assertEqual(
                    (
                        await api.post("/diagnoses", json=self.data, headers=self.auth(token))
                    ).status_code,
                    status,
                )
            self.assertEqual(self.ids, [key])

    async def test_interrupt_before_report_commit(self):
        async def interrupt(pair, *, diagnosis_id, store):
            await self.run_report(pair, diagnosis_id=diagnosis_id, store=store)
            raise RuntimeError("interrupted")

        async with self.client(interrupt) as api:
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                await api.post("/diagnoses", json=self.data)
        async with self.client() as api:
            report = (await api.post("/diagnoses", json=self.data)).json()["report"]
            self.assertEqual(report["diagnosis_id"], self.ids[0])
            self.assertEqual(len(report["evidence"]), 6)
            self.assertEqual(report["outcome"], "未发现显著异常")

    async def test_restart_publishes_finished_job_without_rerun(self):
        from unittest.mock import patch

        from opspilot.queue import DiagnosisQueue
        from opspilot.sessions import SessionService, Start

        data = Start.model_validate(self.data)
        user = self.identities["web"]
        service = SessionService(self.engine, self.run_report)
        with (
            patch("opspilot.sessions.service.publish", side_effect=RuntimeError("lost")),
            self.assertRaisesRegex(RuntimeError, "lost"),
        ):
            await service.start(data, user)
        (job,) = DiagnosisQueue(self.engine).jobs("completed")
        fresh = SessionService(self.engine, self.run_report)
        self.assertIsNone(fresh.get_record(job.diagnosis_id, user).report)
        await fresh.tick()
        self.assertIsNotNone(fresh.get_record(job.diagnosis_id, user).report)
        self.assertEqual(self.ids, [job.diagnosis_id])

    async def test_concurrent(self):
        started = asyncio.Event()
        resume = asyncio.Event()

        async def wait(pair, *, diagnosis_id, store):
            started.set()
            await resume.wait()
            return await self.run_report(pair, diagnosis_id=diagnosis_id, store=store)

        async with self.client(wait) as api:
            first = asyncio.create_task(api.post("/diagnoses", json=self.data))
            await asyncio.wait_for(started.wait(), 3)
            try:
                self.assertEqual((await api.post("/diagnoses", json=self.data)).status_code, 409)
            finally:
                resume.set()
            self.assertEqual((await first).status_code, 200)
            self.assertEqual(len(self.ids), 1)

    async def test_lab_refuses_supplied_metrics_before_reserving_request(self):
        from opspilot.api.application import diagnostic_app

        app = diagnostic_app(self.engine, self.identities, live_lab=True)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer web"},
        ) as client:
            response = await client.post("/diagnoses", json=self.data)
            self.assertEqual(response.status_code, 422)
        with self.engine.connect() as connection:
            self.assertIsNone(connection.execute(select(Diagnosis)).first())

    async def test_service_without_http(self):
        from opspilot.sessions.service import Ask, SessionService, Start
        from opspilot.storage import Conflict, Unavailable

        service = SessionService(self.engine, self.run_report)
        user = self.identities["web"]
        data = Start.model_validate(self.data)
        original = await service.start(data, user)
        self.assertEqual(await service.start(data, user), original)
        self.assertEqual(self.ids, [original.diagnosis_id])
        with self.assertRaises(Conflict):
            await service.start(data.model_copy(update={"event_id": "different"}), user)
        key = original.diagnosis_id
        self.assertEqual(
            service.ask(key, Ask(request_id="q", question="why"), user).questions, ["why"]
        )
        with self.assertRaises(Conflict):
            service.ask(key, Ask(request_id="q", question="when"), user)
        with self.assertRaises(Unavailable):
            service.get_record(key, self.identities["other"])

    async def test_one_thread_per_transaction(self):
        import threading

        from sqlalchemy import event

        owners = {}

        def track(conn, *args):
            owners.setdefault(conn.get_transaction(), set()).add(threading.get_ident())

        for name in ("before_cursor_execute", "commit", "rollback"):
            event.listen(self.engine, name, track)
            self.addCleanup(event.remove, self.engine, name, track)
        async with self.client() as api:
            first = (await api.post("/diagnoses", json=self.data)).raise_for_status()
            with self.assertLogs("uvicorn.error.opspilot") as logs:
                conflict = await api.post("/diagnoses", json={**self.data, "event_id": "other"})
            self.assertEqual(first.status_code, 200)
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(logs.records[-1].error_category, "conflict")
        self.assertGreater(len(owners), 2)
        for threads in owners.values():
            self.assertEqual(len(threads), 1)
            self.assertNotIn(threading.get_ident(), threads)

    async def test_validation_and_database_failure_are_redacted(self):
        from unittest.mock import patch

        from sqlalchemy.exc import OperationalError

        async with self.client() as api:
            data = {**self.data, "pair": "sensitive-marker"}
            bad = await api.post("/diagnoses", json=data)
            self.assertEqual(bad.status_code, 422)
            self.assertNotIn("sensitive-marker", bad.text)
            with (
                patch(
                    "opspilot.sessions.service.reserve",
                    side_effect=OperationalError("sensitive-marker", {}, Exception()),
                ),
                self.assertLogs("uvicorn.error.opspilot") as logs,
            ):
                failed = await api.post("/diagnoses", json=self.data)
            self.assertEqual(failed.status_code, 503)
            self.assertNotIn("sensitive-marker", failed.text + str(logs.output))
            self.assertEqual(logs.records[-1].error_category, "dependency")

    async def test_cancelled_request_releases_lock_and_uses_original_budget(self):
        from opspilot.runtime import Limits
        from opspilot.sessions.service import SessionService, Start

        entered = asyncio.Event()
        resume = asyncio.Event()
        seen = []

        async def run(pair, *, diagnosis_id, store):
            seen.append(store.limits)
            entered.set()
            await resume.wait()
            return await self.run_report(pair, diagnosis_id=diagnosis_id, store=store)

        limits = Limits(calls=4, log_samples=2)
        service = SessionService(self.engine, run, limits)
        data = Start.model_validate(self.data)
        user = self.identities["web"]
        task = asyncio.create_task(service.start(data, user))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        try:
            done, _ = await asyncio.wait([task], timeout=1)
            self.assertIn(task, done)
        finally:
            resume.set()
            await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(task.cancelled())
        fresh = SessionService(self.engine, run)
        await fresh.start(data, user)
        await fresh.start(data.model_copy(update={"request_id": "new"}), user)
        self.assertEqual(seen, [limits, Limits()])
