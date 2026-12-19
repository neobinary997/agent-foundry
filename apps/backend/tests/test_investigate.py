import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from opspilot.agent.investigator import investigate, query
from opspilot.evidence.models import Replay
from opspilot.runtime import Decision, Limits, MemoryStore, ModelError, ToolError
from opspilot.tools.registry import invoke

ORDERS = Path(__file__).resolve().parents[3] / "evals/datasets/dev/orders.jsonl"


def sample(index=1):
    rows = ORDERS.read_text().splitlines()
    return Replay(baseline=json.loads(rows[index - 1]), incident=json.loads(rows[index]))


def decision(*keys):
    return Decision(calls=tuple(query(k) for k in keys), input_tokens=1, output_tokens=1)


class InvestigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_restored_investigation_keeps_sample_limit(self):
        store = MemoryStore()
        pair = sample()
        first = await investigate(
            pair, diagnosis_id="resume", store=store, limits=Limits(log_samples=3)
        )
        second = await investigate(
            pair, diagnosis_id="resume", store=store, limits=Limits(log_samples=6)
        )
        self.assertEqual(first, second)
        self.assertEqual((await store.load("resume")).limits.log_samples, 3)

    async def test_sample_limit_for_model_and_fallback(self):
        from opspilot.agent.investigator import CHECKS

        for model in (
            AsyncMock(return_value=decision(*CHECKS)),
            AsyncMock(side_effect=ModelError("offline")),
        ):
            with (
                self.subTest(model=model),
                patch("opspilot.tools.registry.invoke", wraps=invoke) as calls,
            ):
                await investigate(
                    sample(), diagnosis_id="bounded", model=model, limits=Limits(log_samples=3)
                )
                sizes = [
                    call.args[2].limit
                    for call in calls.await_args_list
                    if call.args[1] == "search_logs"
                ]
                self.assertTrue(sizes)
                self.assertEqual(set(sizes), {3})

    async def test_reserve_budget_for_slow_sql(self):
        extras = [
            query("incident").model_copy(
                update={
                    "id": metric,
                    "arguments": {**query("incident").arguments, "metric_set": metric},
                }
            )
            for metric in ("requests", "error_rate", "p99_ms")
        ]
        batch = Decision(
            calls=(query("pool"), query("pool_logs"), *extras, query("downstream")),
            input_tokens=1347,
            output_tokens=589,
        )
        model = AsyncMock(side_effect=[batch, decision("slow_sql")])
        report = await investigate(sample(), diagnosis_id="d", model=model)
        self.assertEqual(report.execution_status, "completed")
        self.assertEqual(report.stop_reason, "evidence_sufficient")
        self.assertTrue(any(e.call_id == "slow_sql" for e in report.trace))
        self.assertFalse(any("需补查连接池、SQL" in gap for gap in report.gaps))

    async def test_different_signals(self):
        for index, first in ((1, "pool"), (7, "downstream")):
            report = await investigate(sample(index), diagnosis_id="d")
            tools = [e for e in report.trace if e.kind == "tool"]
            self.assertEqual(tools[2].call_id, first)
            self.assertEqual(report.stop_reason, "evidence_sufficient")
            self.assertFalse(any(e.kind == "fallback" for e in report.trace))

    async def test_model_loss(self):
        for index, expected in ((1, "连接获取受阻"), (4, "绝对慢查询"), (7, "下游调用超时")):
            model = AsyncMock(side_effect=ModelError("offline"))
            r = await investigate(sample(index), diagnosis_id="d", model=model)
            self.assertEqual(model.await_count, 1)
            self.assertIn(expected, r.summary)
            self.assertEqual(r.outcome, "已定位阻塞点")
            ids = [e.call_id for e in r.trace if e.kind == "tool"]
            self.assertEqual(
                [i for i in ids if i != "pool_logs"][2:], ["pool", "slow_sql", "downstream"]
            )

    async def test_repeat_and_early_stop(self):
        for step in (decision(), decision("incident")):
            model = AsyncMock(return_value=step)
            r = await investigate(sample(), diagnosis_id="d", model=model)
            self.assertEqual(model.await_count, 2)
            self.assertEqual(sum(e.kind == "fallback" for e in r.trace), 1)
            self.assertEqual(sum(e.cached for e in r.trace), 2 if step.calls else 0)
            self.assertTrue(any(e.no_progress == 2 for e in r.trace))
            self.assertIn("连接获取受阻", r.summary)

    async def test_progress_and_budget(self):
        model = AsyncMock(
            side_effect=[
                decision(),
                decision("downstream"),
                decision(),
                decision("pool"),
                decision("slow_sql"),
            ]
        )
        report = await investigate(sample(), diagnosis_id="d", model=model)
        self.assertEqual(
            [e.no_progress for e in report.trace if e.kind == "policy"], [0, 1, 0, 1, 0, 1]
        )
        limited = await investigate(sample(), diagnosis_id="d", limits=Limits(calls=3))
        self.assertEqual(limited.stop_reason, "budget_exhausted")
        self.assertEqual(limited.execution_status, "partial")
        self.assertEqual(limited.outcome, "已定位阻塞点")
        self.assertFalse(any(e.kind == "fallback" for e in limited.trace))

    async def test_failed_fallback_tool_does_not_loop(self):
        async def fail_pool(client, name, args):
            if name == "inspect_pool":
                raise ToolError("unavailable")
            return await invoke(client, name, args)

        with patch("opspilot.tools.registry.invoke", fail_pool):
            r = await investigate(
                sample(7), diagnosis_id="d", model=AsyncMock(side_effect=ModelError("offline"))
            )
        self.assertIn("下游调用超时", r.summary)
        self.assertEqual(sum(e.tool == "inspect_pool" for e in r.trace), 1)

    async def test_resume_fallback(self):
        class Capture(MemoryStore):
            saved = None

            async def save(self, state):
                await super().save(state)
                if state.fallback and state.phase == "decide" and len(state.history) == 3:
                    self.saved = self.snapshots["d"]

        store = Capture()
        original = await investigate(
            sample(),
            diagnosis_id="d",
            store=store,
            model=AsyncMock(side_effect=ModelError("offline")),
        )
        self.assertIsNotNone(store.saved)
        store.snapshots["d"] = store.saved
        model = AsyncMock()
        resumed = await investigate(sample(), diagnosis_id="d", store=store, model=model)
        model.assert_not_awaited()
        self.assertEqual(original.summary, resumed.summary)
        self.assertEqual((await store.load("d")).calls_used, 5)

    async def test_timeout_keeps_confirmed_observations(self):
        import asyncio

        async def pause(ctx, tokens):
            if "pool" in ctx.pending_checks:
                return decision("pool")
            await asyncio.sleep(2)
            return decision()

        report = await investigate(
            sample(), diagnosis_id="d", model=pause, limits=Limits(deadline_seconds=0.4)
        )
        self.assertEqual(report.execution_status, "timeout")
        self.assertEqual(report.outcome, "已定位阻塞点")
        self.assertIn("连接获取受阻", report.summary)

    async def test_non_default_limit_and_irrelevant_query(self):
        sql = query("slow_sql")
        sql.arguments["limit"] = 1
        del sql.arguments["instance"]
        irrelevant = query("request")
        seq = [Decision(calls=(c,), input_tokens=1, output_tokens=1) for c in (irrelevant, sql)]
        model = AsyncMock(side_effect=[*seq, decision("pool"), decision("downstream")])
        report = await investigate(sample(4), diagnosis_id="d", model=model)
        self.assertIn("绝对慢查询", report.summary)
        self.assertEqual([e.no_progress for e in report.trace if e.kind == "policy"][:3], [0, 1, 0])
        self.assertEqual(
            {ref for e in report.trace for ref in e.evidence_refs},
            {o["evidence_id"] for o in report.observations},
        )

    async def test_report_retry_without_new_queries(self):
        proposal = AsyncMock(return_value={"diagnosis_id": "foreign", "selections": []})
        report = await investigate(
            sample(), diagnosis_id="d", propose=proposal, can_generate=lambda: True
        )
        self.assertEqual(proposal.await_count, 2)
        self.assertEqual(sum(e.kind == "tool" for e in report.trace), 5)
        self.assertIn("连接获取受阻", report.summary)
        proposal.reset_mock()
        await investigate(
            sample(),
            diagnosis_id="d",
            model=AsyncMock(side_effect=ModelError("offline")),
            propose=proposal,
            can_generate=lambda: True,
        )
        proposal.assert_not_awaited()
