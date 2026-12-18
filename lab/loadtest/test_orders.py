import json
import unittest
from urllib.request import urlopen


class OrdersTest(unittest.TestCase):
    def test_healthy_order(self):
        with urlopen("http://127.0.0.1:18080/orders/1", timeout=3) as response:
            self.assertEqual(json.load(response), {"id": 1, "status": "paid"})
            self.assertTrue(response.headers.get("X-Request-Id"))


class EvidenceTest(unittest.TestCase):
    def test_unlinked_events_only_support_instance_findings(self):
        from lab.loadtest.evidence import correlate

        event = {"service": "orders", "instance": "a", "timestamp": "2026-01-01T00:00:00Z"}
        request = dict(event, request_id="1", event="request")
        missing = dict(event, event="slow_sql")
        lines = [
            request,
            missing,
            dict(request, service="other"),
            dict(request, instance="b"),
            dict(request, timestamp="2026-01-01T00:01:00Z"),
        ]
        grouped, unlinked = correlate(
            lines, "orders", "a", event["timestamp"], "2026-01-01T00:01:00Z"
        )
        self.assertEqual(grouped, {"1": [request]})
        self.assertEqual(unlinked, [missing])

    def test_development_snapshot_replays_without_control_data(self):
        from pathlib import Path

        from lab.loadtest.evidence import correlate

        dataset = Path("evals/datasets/dev/orders.jsonl")
        rows = [json.loads(line) for line in dataset.read_text().splitlines()]
        self.assertEqual(len(rows), 18)
        for row in rows:
            self.assertFalse({"mode", "fault", "phase", "truth"} & row.keys())
            grouped, missing = correlate(
                row["events"], "orders", "orders-1", row["start"], row["end"]
            )
            self.assertFalse(missing)
            self.assertTrue(grouped)
            for group in grouped.values():
                self.assertTrue({"request", "downstream"} <= {e["event"] for e in group})

    def test_snapshot_distinguishes_blocking_points(self):
        from pathlib import Path

        rows = [
            json.loads(line)
            for line in Path("evals/datasets/dev/orders.jsonl").read_text().splitlines()
        ]
        for offset in (0, 9):
            for index in (0, 2, 3, 5, 6, 8):
                window = rows[offset + index]
                self.assertEqual(window["error_rate"], 0)
                self.assertEqual(window["sql"]["count"], 50)
            hold, slow, downstream = (rows[offset + i] for i in (1, 4, 7))
            self.assertGreater(hold["timeouts"], 0)
            self.assertLess(hold["sql"]["mean_ms"], 500)
            self.assertTrue(any(e["event"] == "pool" and e["timeout"] for e in hold["events"]))
            self.assertTrue(
                any(e["event"] == "slow_sql" and e["ms"] >= 500 for e in slow["events"])
            )
            self.assertEqual(downstream["acquire"]["count"], 0)
            self.assertTrue(
                any(
                    e["event"] == "downstream" and e["status"] == "timeout"
                    for e in downstream["events"]
                )
            )
