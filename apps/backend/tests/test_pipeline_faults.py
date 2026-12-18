import asyncio
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
from opspilot.alerts.pipeline import Pipeline, Timeline, create_app
from opspilot.diagnosis.models import Snapshot
from opspilot.queue import DiagnosisQueue
from opspilot.queue import metadata as queue_metadata
from opspilot.runtime import ModelError
from opspilot.sessions import Identity, metadata
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

ORDERS = Path(__file__).resolve().parents[3] / "evals/datasets/dev/orders.jsonl"


class PipelineFaultTests(unittest.IsolatedAsyncioTestCase):
    async def test_first_evidence_to_recovered_report(self):
        for index, kind, conclusion in (
            (1, "pool", "连接获取受阻"),
            (4, "sql", "绝对慢查询"),
            (7, "downstream", "下游调用超时"),
        ):
            with self.subTest(kind=kind):
                await self.exercise(index, kind, conclusion)

    async def exercise(self, index, kind, conclusion):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        engine = create_engine(f"sqlite:///{temp.name}/pipeline.db")
        self.addCleanup(engine.dispose)
        metadata.create_all(engine)
        queue_metadata.create_all(engine)
        baseline, incident = [
            Snapshot.model_validate_json(line)
            for line in ORDERS.read_text().splitlines()[index - 1 : index + 1]
        ]
        now = incident.end
        started = asyncio.Event()
        resume = asyncio.Event()
        windows = []

        async def loader(window):
            windows.append(window)
            started.set()
            await resume.wait()
            # Replay the source aggregates in the pipeline's fixed logical windows.
            source = incident if window.end == incident.end else baseline
            return source.model_copy(update={"start": window.start, "end": window.end})

        model = AsyncMock(side_effect=ModelError("offline"))
        cards = Mock()
        cards.send.return_value = "same-message"
        queue = DiagnosisQueue(engine, clock=lambda: now)
        pipe = Pipeline(
            engine,
            cards,
            base_url="https://reports.invalid",
            subject="developer",
            clock=lambda: now,
            queue=queue,
            loader=loader,
            model=model,
        )
        app = create_app(
            pipe, "fixture", {"reader": Identity("developer", "local", frozenset({"orders"}))}
        )
        alert = {
            "fingerprint": kind,
            "labels": {"service": "orders", "severity": "critical", "alertname": kind},
            "status": "firing",
            "startsAt": incident.start.isoformat(),
        }
        payload = {"version": "4", "receiver": "orders-oncall", "alerts": [alert]}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://reports.invalid"
        ) as api:

            async def send():
                result = await api.post(
                    "/webhooks/alertmanager",
                    json=payload,
                    headers={"Authorization": "Bearer fixture"},
                )
                self.assertEqual(result.status_code, 202, result.text)

            await send()
            await send()
            now += timedelta(seconds=1)
            await pipe.tick()
            try:
                await asyncio.wait_for(started.wait(), timeout=3)
                await pipe.deliver()
                now += timedelta(seconds=1)
                alert.update(status="resolved", endsAt=now.isoformat())
                await send()
                await pipe.deliver()
            finally:
                resume.set()
                await asyncio.gather(*pipe.tasks)
            now += timedelta(seconds=1)
            await pipe.tick()
            await pipe.deliver()
            (job,) = queue.jobs("completed")
            self.assertEqual(job.report["outcome"], "已定位阻塞点")
            self.assertIn(conclusion, job.report["summary"])
            references = {item["evidence_id"] for item in job.report["observations"]}
            self.assertTrue(references)
            for finding in job.report["findings"]:
                self.assertNotIn("泄漏", finding["conclusion"])
                self.assertNotIn("导致", finding["conclusion"])
                for ref in finding["evidence"]:
                    self.assertEqual(ref["diagnosis_id"], job.diagnosis_id)
                    self.assertIn(ref["evidence_id"], references)
            self.assertTrue(any(e["kind"] == "fallback" for e in job.report["trace"]))
            model.assert_awaited_once()
            self.assertEqual(len(windows), 2)
            self.assertEqual(max(w.end for w in windows), incident.end)
            calls = cards.send.call_args_list
            self.assertEqual(
                [call.args[1] for call in calls], [None, "same-message", "same-message"]
            )
            final = calls[-1].args[2]
            self.assertIn("已恢复", final.title)
            self.assertEqual((await api.get(final.url)).status_code, 401)
            page = await api.get(final.url, headers={"Authorization": "Bearer reader"})
            self.assertEqual(page.status_code, 200)
            self.assertIn(conclusion, page.text)
            with Session(engine) as db:
                timeline = list(db.scalars(select(Timeline).order_by(Timeline.sequence)))
                self.assertEqual({row.diagnosis_id for row in timeline}, {job.diagnosis_id})
                self.assertEqual(
                    [row.action for row in timeline],
                    [
                        "firing",
                        "enqueue",
                        "started",
                        "collect",
                        "notification:started",
                        "recover",
                        "notification:recovered",
                        "report:已定位阻塞点",
                        "notification:finished",
                    ],
                )
                self.assertEqual(timeline[0].at, incident.end.isoformat())
                self.assertEqual(timeline[-1].at, now.isoformat())
