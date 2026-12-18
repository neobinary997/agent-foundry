import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx
from opspilot.diagnosis import lab
from opspilot.diagnosis.investigate import investigate
from opspilot.diagnosis.models import Replay, Snapshot

START = datetime(2026, 12, 18, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
MATRIX = [
    {
        "metric": {"__name__": "hikaricp_connections_timeout_total"},
        "values": [[START.timestamp() + 1, 5], [START.timestamp() + 16, 8]],
    }
]


def event(kind, **fields):
    data = {
        "service": "orders",
        "instance": "orders-1",
        "timestamp": START.isoformat(),
        "event": kind,
        **fields,
    }
    return ["0", json.dumps(data)]


REQUEST = event("request", ms=20, status=200)
TIMEOUT = event("downstream", status="timeout", request_id="slow")


async def diagnose(prometheus, loki):
    pair = Replay(
        baseline=Snapshot(start=START - MINUTE, end=START),
        incident=Snapshot(start=START, end=START + MINUTE),
    )

    async def load(phase):
        def respond(request):
            result = prometheus if request.url.port == 19090 else loki
            if isinstance(result, httpx.HTTPError):
                raise result
            if isinstance(result, int):
                return httpx.Response(result)
            return httpx.Response(200, json={"status": "success", "data": {"result": result}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("opspilot.integrations.telemetry.httpx.AsyncClient", return_value=client):
            return await lab.load(getattr(pair, phase), prometheus_url="http://127.0.0.1:19090")

    return await investigate(pair, diagnosis_id="failure", loader=load)


def observation(report, source):
    return next(
        o for o in report.observations if o["source"] == source and o["phase"] == "incident"
    )


class SourceFailures(unittest.IsolatedAsyncioTestCase):
    async def test_capped_logs_keep_metrics_and_samples_without_whole_window_totals(self):
        streams = [{"values": [REQUEST] * (lab.LOG_LIMIT - 1) + [TIMEOUT]}]
        report = await diagnose(MATRIX, streams)
        self.assertEqual(report.outcome, "已定位阻塞点")
        self.assertEqual(observation(report, "inspect_pool")["values"]["timeouts"], 3)
        basic = observation(report, "query_metrics")
        self.assertEqual(basic["status"], "truncated")
        self.assertTrue(basic["truncated"])
        self.assertTrue(all(e.value is None and e.truncated for e in report.evidence))
        self.assertIn("下游调用超时", report.summary)
        self.assertIn("截断", report.summary)

    async def test_sql_buckets_do_not_hide_a_missing_request_window(self):
        buckets = [
            {
                "metric": {
                    "__name__": "orders_sql_seconds_bucket",
                    "fingerprint": "query",
                    "le": upper,
                },
                "values": [[START.timestamp() + 1, 0], [START.timestamp() + 16, 40]],
            }
            for upper in ("0.2", "+Inf")
        ]
        report = await diagnose(buckets, [{"values": [REQUEST] * lab.LOG_LIMIT}])
        basic = observation(report, "query_metrics")
        self.assertEqual(basic["status"], "success")
        self.assertEqual(basic["values"]["sql_p95"][0]["count"], 40)
        self.assertEqual(basic["values"]["request_status"], "truncated")
        self.assertTrue(all(e.value is None and e.truncated for e in report.evidence))

    async def test_loki_failures_keep_prometheus(self):
        for response, status in (
            (httpx.ReadTimeout("test"), "timeout"),
            (403, "denied"),
            (503, "error"),
            ([{"values": [TIMEOUT, ["0", "not-json"]]}], "error"),
            ([], "empty"),
        ):
            with self.subTest(status=status):
                report = await diagnose(MATRIX, response)
                self.assertIn("连接获取受阻", report.summary)
                self.assertNotIn("下游调用超时", report.summary)
                self.assertEqual(observation(report, "search_logs")["status"], status)

    async def test_prometheus_failure_keeps_loki(self):
        for failure in (httpx.ConnectError("test"), [*MATRIX, {"metric": {}}]):
            with self.subTest(failure=failure):
                report = await diagnose(failure, [{"values": [REQUEST, TIMEOUT]}])
                self.assertIn("下游调用超时", report.summary)
                self.assertNotIn("连接获取受阻", report.summary)
                self.assertEqual(observation(report, "inspect_pool")["status"], "error")
                self.assertEqual(observation(report, "query_metrics")["values"]["requests"], 1)

    async def test_both_failed(self):
        report = await diagnose(503, 401)
        self.assertEqual(report.outcome, "调查失败")
        self.assertFalse(report.findings)
        self.assertIn("人工", report.summary)
        self.assertEqual(observation(report, "search_logs")["status"], "denied")
        self.assertEqual(observation(report, "inspect_pool")["status"], "error")
