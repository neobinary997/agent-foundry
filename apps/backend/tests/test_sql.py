import unittest
from datetime import UTC, datetime, timedelta

from opspilot.diagnosis.causes import Thresholds
from opspilot.diagnosis.replay import Window
from opspilot.diagnosis.sql import Execution, Histogram, assess_sql

START = datetime(2026, 12, 18, 2, 0, tzinfo=UTC)
STEP = timedelta(minutes=10)


def win(n):
    return Window(start=START + n * STEP, end=START + (n + 1) * STEP)


def hist(n, ms, count=30, key="a", service="orders"):
    return Histogram(service=service, fingerprint=key, interval=win(n), bins={ms: count})


def event(ms):
    return Execution(service="orders", fingerprint="a", timestamp=START, ms=ms)


class SqlTests(unittest.TestCase):
    def test_boundaries(self):
        history = [
            hist(-2, 2000),
            hist(-1, 100),
            hist(0, 200, 15),
            hist(0, 200, 15),
            hist(0, 5000, key="b"),
            hist(-1, 5000, service="other"),
        ]
        result = assess_sql("orders", "a", win(0), history)
        self.assertEqual(result.relative, "SQL 性能退化")
        self.assertFalse(result.slow)
        self.assertEqual(result.baseline.p95_ms, 100)
        self.assertEqual(result.incident.count, 30)
        for threshold in (Thresholds(ratio=2.1), Thresholds(increase_ms=101)):
            self.assertIsNone(
                assess_sql("orders", "a", win(0), history, thresholds=threshold).relative
            )

    def test_independent(self):
        for ms in (100, 500):
            result = assess_sql(
                "orders", "a", win(0), [hist(-1, ms), hist(0, 500)], [event(499), event(500)]
            )
            self.assertEqual(result.slow, (event(500),))
            self.assertEqual(bool(result.relative), ms == 100)
        for b, f in ((0, 30), (29, 30), (30, 29)):
            result = assess_sql(
                "orders", "a", win(0), [hist(-1, 100, b), hist(0, 500, f)], [event(500)]
            )
            self.assertIn("基线可信度不足", result.relative)
            self.assertEqual(result.slow, (event(500),))

    def test_other(self):
        history = [hist(-1, 100, key="other"), hist(0, 300, key="other")]
        self.assertIsNone(assess_sql("orders", "other", win(0), history).relative)
