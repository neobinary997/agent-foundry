import unittest
from datetime import UTC, datetime, timedelta

from opspilot.diagnosis.investigate import investigate
from opspilot.diagnosis.lab import apply_series
from opspilot.diagnosis.models import Replay, Snapshot


def snapshot(n):
    start = datetime(2026, 12, 18, 2, 0, tzinfo=UTC) + timedelta(minutes=n)
    return Snapshot(
        start=start, end=start + timedelta(minutes=1), requests=100, error_rate=0, p99_ms=50
    )


def bucket(row, bound, count, key="order_by_id"):
    t = row.start.timestamp()
    return {
        "metric": {"__name__": "orders_sql_seconds_bucket", "le": bound, "fingerprint": key},
        "values": [[t + 1, "10"], [t + 15, str(10 + count)]],
    }


class LiveSQLTests(unittest.IsolatedAsyncioTestCase):
    async def test_sql_without_logs(self):
        pair = Replay(baseline=snapshot(-1), incident=snapshot(0))

        async def load(phase):
            row = getattr(pair, phase)
            apply_series(
                row,
                [
                    bucket(row, "0.1", 30 if phase == "baseline" else 0),
                    bucket(row, "0.2", 30),
                    bucket(row, "+Inf", 30),
                    bucket(row, "+Inf", 80, "other"),
                ],
            )
            return row

        report = await investigate(pair, diagnosis_id="test", loader=load)
        self.assertIn("SQL 性能退化", report.summary)
        self.assertEqual(report.outcome, "已定位阻塞点")
        self.assertEqual(len(report.findings[0].evidence), 2)
        self.assertEqual(
            {e.evidence_id for e in report.findings[0].evidence},
            {o["evidence_id"] for o in report.observations if o.get("origin") == "loki+prometheus"},
        )

    async def test_missing_baseline_or_infinite_tail(self):
        row = snapshot(0)
        apply_series(row, [bucket(row, "0.5", 20), bucket(row, "+Inf", 30)])
        self.assertFalse(row.sql_p95)
        apply_series(row, [bucket(row, "0.5", 30), bucket(row, "+Inf", 30)])
        pair = Replay(baseline=snapshot(-1), incident=row)
        report = await investigate(pair, diagnosis_id="test")
        self.assertIn("基线可信度不足", report.summary)
        self.assertNotIn("SQL 性能退化", report.summary)
