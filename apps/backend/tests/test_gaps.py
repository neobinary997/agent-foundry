import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
from opspilot.api import diagnostic_app
from opspilot.diagnosis.investigate import investigate
from opspilot.diagnosis.models import Replay, Snapshot, Window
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

    async def test_relative_sql_card_ignores_wording(self):
        from opspilot.notifications.presentation import facts

        pair = snapshots(50)
        for row in (pair.baseline, pair.incident):
            row.sql_p95[0].count = 100
        pair.incident.sql_p95[0].p95_ms = 250
        report = await investigate(pair, diagnosis_id="relative")
        self.assertIn("SQL 性能退化", report.summary)
        self.assertNotIn("绝对慢查询", report.summary)
        (finding,) = report.findings
        report.findings = (finding.model_copy(update={"conclusion": "绝对慢查询 private-id"}),)
        card = " ".join(facts(report))
        self.assertIn("SQL 性能退化", card)
        self.assertNotIn("绝对慢查询", card)

    async def test_live_windows_checked_before_collecting(self):
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        metadata.create_all(engine)
        calls = []

        async def load(window):
            calls.append(window)
            return Snapshot(start=window.start, end=window.end)

        app = diagnostic_app(
            engine,
            {"test": Identity("a", "web", frozenset({"orders"}))},
            live_lab=True,
            loader=load,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://test",
            headers={"Authorization": "Bearer test"},
        ) as api:
            for i, (start, end, duration) in enumerate(
                [(-2, -1, 1), (-2, 0, 1), (-61, 0, 61), (-60, 0, 60)]
            ):

                def stamp(minutes):
                    return (
                        datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)
                    ).isoformat()

                pair = {
                    "baseline": {"start": stamp(start), "end": stamp(end)},
                    "incident": {"start": stamp(0), "end": stamp(duration)},
                }
                with self.subTest(i=i):
                    response = await api.post(
                        "/diagnoses",
                        json={
                            "service": "orders",
                            "event_id": "e",
                            "request_id": str(i),
                            "pair": pair,
                        },
                    )
                    if i < 3:
                        self.assertEqual(response.status_code, 422)
                        self.assertFalse(calls)
                    else:
                        response.raise_for_status()
                        self.assertEqual(len(calls), 2)

    async def test_unaligned_legacy_gaps_do_not_hide_new_entries(self):
        from opspilot.presentation import visible_gaps

        for codes in (["interrupted"], ["interrupted", "pool", "metric"]):
            with self.subTest(codes=codes):
                report = await investigate(snapshots(50), diagnosis_id="gap")
                report.gaps = ["旧记录一", "旧记录二"]
                report.gap_codes = codes
                report.record_gap("pool", "调查中断样式的普通缺口")
                report.record_gap("interrupted", "隐藏的新中断")
                restored = type(report).model_validate_json(report.model_dump_json())
                self.assertEqual(
                    visible_gaps(restored),
                    [
                        ("legacy", "旧记录一"),
                        ("legacy", "旧记录二"),
                        ("pool", "调查中断样式的普通缺口"),
                    ],
                )

    async def test_gap_filtering_uses_codes_and_reads_old_snapshots(self):
        from opspilot.diagnosis import replay as legacy
        from opspilot.diagnosis.models import DiagnosisTarget, Report
        from opspilot.notifications.presentation import gaps

        self.assertIs(legacy.Report, Report)
        self.assertIs(legacy.Replay, DiagnosisTarget)
        self.assertIs(legacy.Snapshot, Snapshot)
        self.assertIs(legacy.Window, Window)
        report = await investigate(snapshots(50), diagnosis_id="gap")
        report.record_gap("interrupted", "新中断文案")
        report.record_gap("pool", "调查中断样式的普通缺口")
        self.assertEqual(gaps(report), ["调查中断样式的普通缺口"])
        old = report.model_dump_json(exclude={"gap_codes", "gap_kinds"})
        restored = legacy.Report.model_validate_json(old)
        self.assertEqual(restored.gaps, report.gaps)
        # Historical snapshots only carry display text, so they use the old prefixes.
        restored.gaps = ["调查中断，请人工复核检查点", "连接池缺少可复核证据"]
        self.assertEqual(gaps(restored), ["连接池缺少可复核证据"])
        self.assertEqual(restored.gap_codes, [])
