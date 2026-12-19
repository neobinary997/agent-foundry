import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

from opspilot.agent.investigator import investigate, query
from opspilot.evidence.models import Replay, Snapshot
from opspilot.runtime import Decision, ToolError
from opspilot.tools.readonly import PoolQuery
from opspilot.tools.registry import invoke


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_protocol_never_leaks_response(self):
        client = Mock()
        client.call_tool = AsyncMock(
            return_value=Mock(isError=False, structuredContent={"secret": "sensitive-marker"})
        )
        with self.assertRaises(ToolError) as error:
            await invoke(client, "inspect_pool", PoolQuery(service="orders", window="incident"))
        self.assertNotIn("sensitive-marker", str(error.exception))

    async def test_live_and_replay_share_rules_and_references(self):
        now = datetime(2026, 1, 1, tzinfo=UTC)
        delta = timedelta(minutes=1)
        pair = Replay(
            baseline=Snapshot(start=now - delta, end=now),
            incident=Snapshot(start=now, end=now + delta),
        )
        recorded = pair.model_copy(deep=True)
        recorded.incident.timeouts = 3
        recorded.incident.events = [
            {
                "service": "orders",
                "event": "slow_sql",
                "instance": "orders-1",
                "timestamp": now.isoformat(),
                "ms": 750,
                "sql": "sensitive-marker",
                "params": "sensitive-marker",
            }
        ]

        async def source(phase):
            return getattr(recorded, phase)

        async def plan(ctx, tokens):
            self.assertNotIn("sensitive-marker", ctx.model_dump_json())
            return Decision(calls=(query(ctx.pending_checks[0]),), input_tokens=0, output_tokens=0)

        def signature(report):
            self.assertNotIn("sensitive-marker", report.model_dump_json())
            evidence = {item["evidence_id"]: item for item in report.observations}
            checks = []
            for finding in report.findings:
                for ref in finding.evidence:
                    item = evidence[ref.evidence_id]
                    self.assertEqual(item["diagnosis_id"], report.diagnosis_id)
                    checks.append(
                        (
                            finding.kind,
                            finding.status,
                            item["source"],
                            item["window"],
                            item["target"],
                            item["phase"],
                        )
                    )
            return checks

        live = await investigate(pair, diagnosis_id="live", model=plan, loader=source)
        replay = await investigate(recorded, diagnosis_id="replay", model=plan)
        self.assertEqual({f.kind for f in live.findings}, {"pool_blocked", "slow_sql"})
        self.assertEqual(signature(live), signature(replay))

    async def test_transport_alternate_port_and_bad_protocol(self):
        from unittest.mock import patch

        import httpx
        from opspilot.evidence.models import Window
        from opspilot.tools.lab import load

        requests = []

        def respond(request):
            requests.append(request.url.port)
            if request.url.port == 29090:
                return httpx.Response(200, json={"status": "success", "data": {"result": []}})
            return httpx.Response(200, json={"status": "success", "data": {"result": "raw-marker"}})

        now = datetime(2026, 1, 1, tzinfo=UTC)
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("opspilot.integrations.telemetry.httpx.AsyncClient", return_value=client):
            row = await load(
                Window(start=now, end=now + timedelta(minutes=1)),
                prometheus_url="http://127.0.0.1:29090",
            )
        self.assertCountEqual(requests, [29090, 13100])
        self.assertNotIn("inspect_pool", row.tool_errors)
        self.assertEqual(row.tool_errors["search_logs"], "error")
        self.assertNotIn("raw-marker", row.model_dump_json())
