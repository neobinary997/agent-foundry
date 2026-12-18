import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
from opspilot.api import diagnostic_app
from opspilot.diagnosis.investigate import investigate
from opspilot.diagnosis.replay import Replay, Snapshot, Window
from opspilot.notifications.dispatch import Notice, Notifications
from opspilot.notifications.presentation import suggestions
from opspilot.sessions import Identity, metadata
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool


def snapshots(p99=500):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    delta = timedelta(minutes=1)
    metrics = {
        "requests": 200,
        "error_rate": 0,
        "timeouts": 0,
        "sql_p95": [{"fingerprint": "select1", "count": 200, "p95_ms": 50}],
    }
    return Replay(
        baseline=Snapshot(start=start - delta, end=start, p99_ms=50, **metrics),
        incident=Snapshot(start=start, end=start + delta, p99_ms=p99, **metrics),
    )


class GapTests(unittest.IsolatedAsyncioTestCase):
    async def test_unexplained_latency_across_api_page_and_card(self):
        pair = snapshots()
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        metadata.create_all(engine)
        app = diagnostic_app(engine, {"test": Identity("local", "web", frozenset({"orders"}))})
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://test.invalid",
            headers={"Authorization": "Bearer test"},
        ) as api:
            data = {
                "service": "orders",
                "request_id": "case",
                "event_id": "incident",
                "pair": pair.model_dump(mode="json"),
            }
            response = await api.post("/diagnoses", json=data)
            record = response.raise_for_status().json()
            key = record["diagnosis_id"]
            page = await api.get(f"/reports/{key}")
        report = record["report"]
        self.assertEqual(report["outcome"], "证据不足")
        self.assertTrue(report["gaps"])
        self.assertFalse(report["findings"])
        transport = Mock()
        transport.send.return_value = "message"
        bot = Notifications(engine, transport, "https://test.invalid")
        window = Window(start=pair.incident.start, end=pair.incident.end)
        bot.publish(Notice(diagnosis_id=key, phase="finished", severity="warning", window=window))
        card = transport.send.call_args.args[-1]
        for view in (report["summary"], page.raise_for_status().text, card.text):
            with self.subTest(view=view[:40]):
                for expected in (
                    "已查",
                    "连接池",
                    "慢查询",
                    "下游",
                    "缺少慢请求",
                    "按实例和请求编号",
                ):
                    self.assertIn(expected, view)

    async def test_stable_metrics_do_not_require_follow_up(self):
        report = await investigate(snapshots(50), diagnosis_id="normal")
        self.assertEqual(report.outcome, "未发现显著异常")
        self.assertFalse(report.gaps)
        self.assertFalse(suggestions(report))
        self.assertNotIn("建议", report.summary)

    async def test_verified_pool_evidence_survives_log_failure(self):
        pair = snapshots()
        pair.incident.timeouts = 3
        pair.incident.tool_errors["search_logs"] = "denied"
        report = await investigate(pair, diagnosis_id="pool")
        self.assertEqual(report.outcome, "已定位阻塞点")
        self.assertIn("拒绝访问", report.summary)
        self.assertNotIn("slow_request", report.gap_kinds)
        self.assertNotIn("slow_sql", report.checked)
        evidence = {item["evidence_id"] for item in report.observations}
        self.assertTrue(report.findings)
        for finding in report.findings:
            for ref in finding.evidence:
                self.assertEqual(ref.diagnosis_id, report.diagnosis_id)
                self.assertIn(ref.evidence_id, evidence)

    async def test_all_sources_unavailable(self):
        pair = snapshots()
        for row in (pair.baseline, pair.incident):
            row.tool_errors = dict.fromkeys(
                ("query_metrics", "inspect_pool", "search_logs"), "timeout"
            )
        report = await investigate(pair, diagnosis_id="failed")
        self.assertEqual(report.outcome, "调查失败")
        self.assertIn("超时", report.summary)
        self.assertIn("人工接手", report.summary)
        self.assertFalse(report.findings)
