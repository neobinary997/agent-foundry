import json
import unittest
from datetime import datetime
from pathlib import Path

import httpx
from opspilot.api.application import app

ORDERS = Path(__file__).resolve().parents[3] / "evals/datasets/dev/orders.jsonl"


class ReportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pair = {
            "baseline": {"start": "2026-12-18T08:00:00+08:00", "end": "2026-12-18T00:01:00Z"},
            "incident": {"start": "2026-12-18T00:01:00Z", "end": "2026-12-18T00:02:00Z"},
        }
        for row in self.pair.values():
            row.update(requests=100, error_rate=0, p99_ms=25)

    async def post(self, status=200):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post("/diagnoses/replay", json=self.pair)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def test_orders(self):
        with ORDERS.open() as rows:
            self.pair = {phase: json.loads(next(rows)) for phase in self.pair}
        report = await self.post()
        items = report["evidence"]
        self.assertEqual(len({i["evidence_id"] for i in items}), 6)
        self.assertEqual([i["value"] for i in items], [50, 0, 24.33, 50, 0.76, 1222.42])
        self.assertTrue(all(i["status"] == "success" and not i["truncated"] for i in items))
        a, b = items[0]["window"], items[-1]["window"]
        self.assertEqual(a["end"], b["start"])

        def duration(w):
            return datetime.fromisoformat(w["end"]) - datetime.fromisoformat(w["start"])

        self.assertEqual(duration(a), duration(b))
        self.assertNotEqual(a, items[0]["captured"])
        self.assertEqual(report["outcome"], "证据不足")
        self.assertIn("P99 不稳定", report["summary"])
        self.assertIn("incident.error_rate", report["summary"])

    async def test_normal_with_stale_alert(self):
        self.pair["incident"]["events"] = [{"timestamp": "2025-12-18T00:00:00Z", "event": "alert"}]
        report = await self.post()
        self.assertEqual(report["outcome"], "未发现显著异常")
        self.assertEqual(report["evidence"][0]["captured"]["start"], "2026-12-18T00:00:00Z")
        self.assertEqual(report["gaps"], [])
        self.pair["incident"]["requests"] = 99
        self.assertEqual((await self.post())["outcome"], "证据不足")

    async def test_uncovered_baseline_cannot_establish_normality(self):
        self.pair["baseline"]["end"] = "2026-12-18T00:00:30Z"
        report = await self.post()
        self.assertEqual(report["outcome"], "证据不足")
        self.assertIn("采集窗", report["summary"])

    async def test_unrepresentable_baseline(self):
        self.pair["incident"]["end"] = "9999-12-31T00:00:00Z"
        await self.post(422)

    async def test_missing_and_failure(self):
        del self.pair["incident"]["p99_ms"]
        report = await self.post()
        self.assertEqual(report["execution_status"], "completed")
        self.assertEqual(report["outcome"], "证据不足")
        self.assertEqual(report["evidence"][-1]["status"], "missing")
        for window in self.pair.values():
            for field in ("p99_ms", "requests", "error_rate"):
                window.pop(field, None)
        report = await self.post()
        self.assertEqual(report["execution_status"], "failed")
        self.assertEqual(report["outcome"], "调查失败")

    async def test_invalid_window_and_metrics(self):
        self.pair["incident"]["error_rate"] = 2
        await self.post(422)
        self.pair["incident"]["error_rate"] = 0
        for start in ("2026-12-18T00:01:00", "2026-12-18T00:00:30Z", "2026-12-18T00:03:00Z"):
            self.pair["incident"]["start"] = start
            await self.post(422)
