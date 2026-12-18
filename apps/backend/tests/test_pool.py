import unittest
from pathlib import Path

from opspilot.diagnosis.models import Replay, Snapshot
from opspilot.diagnosis.pool import PoolThresholds, assess_pool
from opspilot.diagnosis.readonly import ReadOnlyTools

BASE = {"service": "orders", "window": "incident"}
LOG = {**BASE, "event_type": "pool", "limit": 1}


class PoolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[3] / "evals/datasets/dev/orders.jsonl"
        with path.open() as rows:
            self.pair = Replay(
                baseline=Snapshot.model_validate_json(next(rows)),
                incident=Snapshot.model_validate_json(next(rows)),
            )
        self.tools = ReadOnlyTools("d", self.pair)

    async def test_mcp(self):
        async with self.tools.session() as client:
            result = await client.call_tool("query_metrics", {**BASE, "metric_set": "basic"})
            self.assertEqual(result.structuredContent["values"]["requests"], 50)
            result = await client.call_tool("inspect_pool", BASE)
            self.assertEqual(result.structuredContent["values"]["timeouts"], 38)
            result = await client.call_tool("search_logs", LOG)
            self.assertEqual(len(result.structuredContent["values"]["samples"]), 1)
        evidence = list(self.tools.evidence.values())
        finding = assess_pool("d", evidence)
        self.assertTrue(finding.confirmed)
        self.assertIn("慢查询", finding.gaps[0])
        self.assertEqual(finding.evidence_refs, (evidence[1].evidence_id,))
        with self.assertRaises(ValueError):
            assess_pool("other", evidence)

    async def test_reject_before_loading(self):
        calls = []

        async def load(phase):
            calls.append(phase)
            return self.pair.incident

        tools = ReadOnlyTools("d", self.pair, loader=load)
        async with tools.session() as client:
            for name, query in [
                ("query_metrics", {**BASE, "metric_set": "up{}"}),
                ("inspect_pool", {**BASE, "instance": "orders-2"}),
                ("inspect_pool", {**BASE, "service": "other"}),
                ("inspect_pool", {**BASE, "window": "last_year"}),
                ("inspect_pool", {**BASE, "query": "sum(up)"}),
                ("search_logs", {**LOG, "limit": 21}),
                ("search_logs", {**LOG, "limit": "1"}),
                ("search_logs", {**LOG, "request_id": "a"}),
                ("unknown", BASE),
            ]:
                self.assertTrue((await client.call_tool(name, query)).isError)
        self.assertFalse(calls)

    async def test_scope_and_truncation(self):
        sample = self.pair.incident.events[-1]
        self.pair.incident.events.extend([dict(sample, instance="orders-2"), dict(sample, ms=40)])
        result = await self.tools.call("search_logs", {**LOG, "limit": 10})
        self.assertEqual([e["instance"] for e in result["values"]["samples"]], ["orders-1"] * 2)
        result = await self.tools.call("search_logs", LOG)
        self.assertTrue(result["truncated"])
        summary = assess_pool("d", list(self.tools.evidence.values())).summary
        self.assertNotIn("单个请求", summary)
        self.assertIn("连接获取超时", summary)
        scoped = {**LOG, "instance": "orders-1", "request_id": sample["request_id"]}
        result = await self.tools.call("search_logs", scoped)
        self.assertTrue(result["truncated"])
        self.assertNotIn("count", result["values"])
        result = await self.tools.call("search_logs", {**scoped, "limit": 10})
        self.assertEqual([e["instance"] for e in result["values"]["samples"]], ["orders-1"] * 2)
        result = await self.tools.call("search_logs", {**scoped, "request_id": "missing"})
        self.assertEqual(result["status"], "empty")
        for status in ("denied", "timeout"):
            self.pair.incident.tool_errors["search_logs"] = status
            result = await self.tools.call("search_logs", scoped)
            self.assertEqual(result["status"], status)
            self.assertEqual(result["values"], {})

    async def test_wait_boundaries(self):
        async def check(wait, mean, timeout_count=0, thresholds=None):
            row = self.pair.incident
            row.timeouts = timeout_count
            row.wait_ms = wait
            row.acquire["mean_ms"] = mean
            item = await self.tools.call("inspect_pool", BASE)
            return assess_pool(
                "d", [self.tools.evidence[item["evidence_id"]]], thresholds or PoolThresholds()
            )

        self.assertFalse((await check(None, 250)).confirmed)
        self.assertFalse((await check(599, 250)).confirmed)
        self.assertFalse((await check(600, 249)).confirmed)
        self.assertTrue((await check(600, 250)).confirmed)
        self.assertTrue(
            (
                await check(599, 249, thresholds=PoolThresholds(wait_ms=599, acquire_ms=249))
            ).confirmed
        )
        one = await check(None, 0, 1)
        self.assertFalse(one.confirmed)
        self.assertIn("单个请求", one.summary)
