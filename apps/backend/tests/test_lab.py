import json
import unittest
from unittest.mock import patch

import httpx
from opspilot.diagnosis import lab
from opspilot.diagnosis.replay import Window


class LabTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_local_sources(self):
        window = Window(start="2026-12-18T00:00:00Z", end="2026-12-18T00:01:00Z")
        t = window.start.timestamp()
        matrix = [
            {
                "metric": {"__name__": "hikaricp_connections_timeout_total"},
                "values": [
                    [t - 1, "500"],
                    [t + 1, "10"],
                    [t + 16, "15"],
                    [t + 31, "2"],
                    [t + 60, "300"],
                ],
            }
        ]

        def request(ms, status, instant):
            return [
                "0",
                json.dumps(
                    {
                        "event": "request",
                        "timestamp": instant.isoformat(),
                        "instance": "orders-1",
                        "service": "orders",
                        "ms": ms,
                        "status": status,
                    }
                ),
            ]

        streams = [
            {
                "values": [
                    request(1, 200, window.start),
                    request(200, 503, window.start),
                    request(900, 503, window.end),
                ]
            }
        ]

        def read(req):
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.url.host, "127.0.0.1")
            self.assertIn(req.url.port, [19090, 13100])
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"result": matrix if req.url.port == 19090 else streams},
                },
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(read))
        with patch("opspilot.integrations.telemetry.httpx.AsyncClient", return_value=client):
            row = await lab.load(window)
        self.assertEqual((row.requests, row.error_rate, row.p99_ms, row.timeouts), (2, 0.5, 200, 7))
        with self.assertRaises(ValueError):
            lab.apply_logs(row, [{"values": [["0", "{}"]] * lab.LOG_LIMIT}])

    async def test_block_long_window(self):
        with self.assertRaises(ValueError):
            await lab.load(Window(start="2026-12-18T00:00:00Z", end="2026-12-18T01:00:01Z"))
