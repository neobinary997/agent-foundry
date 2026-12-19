import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

from opspilot.agent.investigator import investigate
from opspilot.config.catalog import ORDERS, Catalog, Service
from opspilot.evidence.models import Replay, Snapshot
from opspilot.reports.presentation import facts
from opspilot.runtime import Call, Decision, MemoryStore
from opspilot.tools.lab import apply_series, selector
from opspilot.tools.readonly import ReadOnlyTools

SERVICE = Service(
    target=ORDERS,
    receiver="dev",
    capabilities=frozenset(),
    gauges={"jvm_pause_ms"},
    log_events={"gc_pause"},
    runbooks={"jvm": "对照 GC 停顿与请求延迟"},
)
CATALOG = Catalog(entries=(SERVICE,))
QUESTION = "为什么服务变慢了？"


def sample():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    minute = timedelta(minutes=1)

    def row(start, peak):
        snap = Snapshot(
            start=start, end=start + minute, requests=500, p99_ms=peak + 40, error_rate=0
        )
        apply_series(
            snap,
            [
                {
                    "metric": {"job": "orders", "node": "orders-1", "__name__": "jvm_pause_ms"},
                    "values": [[start.timestamp(), peak], [snap.end.timestamp(), 10000]],
                }
            ],
            SERVICE,
        )
        return snap

    pair = Replay(question=QUESTION, baseline=row(now - minute, 10), incident=row(now, 900))
    pair.incident.events = [
        {
            "service": "orders",
            "instance": "orders-1",
            "timestamp": now.isoformat(),
            "event": "gc_pause",
            "ms": 900,
            "message": "raw-marker",
        }
    ]
    return pair


def call(name, **arguments):
    return Call(id=name + arguments.get("window", ""), name=name, arguments=arguments)


def decide(*calls):
    return Decision(input_tokens=25, output_tokens=20, calls=calls)


class GeneralInvestigation(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_issue_with_no_specialist_rules(self):
        self.assertIn("jvm_pause_ms", selector(SERVICE))
        pair = sample()
        store = MemoryStore()

        async def planner(ctx, tokens):
            self.assertFalse(ctx.pending_checks)
            self.assertIn(QUESTION, ctx.task.objective)
            self.assertNotIn("inspect_pool", ctx.tools)
            self.assertNotIn("raw-marker", ctx.model_dump_json())
            last = ctx.results[-1]
            if last.name == "query_metrics":
                self.assertIn("jvm_pause_ms", ctx.instructions)
                return decide(call("read_runbook", topic="jvm"))
            if last.name == "read_runbook":
                self.assertIn("GC", last.observation.summary)
                return decide(
                    *(
                        call("query_gauge", service="orders", metric="jvm_pause_ms", window=w)
                        for w in ("baseline", "incident")
                    )
                )
            if last.name == "query_gauge":
                self.assertIn("900.0", last.observation.summary)
                return decide(
                    call(
                        "search_logs",
                        service="orders",
                        event_type="gc_pause",
                        window="incident",
                        limit=4,
                    )
                )
            self.assertIn("gc_pause", last.observation.summary)
            return decide(
                call(
                    "propose_hypothesis",
                    explanation="GC 停顿可能与延迟有关",
                    evidence_ids=[r.observation.evidence_refs[0] for r in ctx.results[-3:]],
                )
            )

        report = await investigate(
            pair, diagnosis_id="jvm", catalog=CATALOG, model=planner, store=store
        )
        self.assertEqual(report.findings, ())
        self.assertEqual(report.outcome, "证据不足")
        self.assertEqual(report.execution_status, "completed")
        self.assertEqual(len(report.hypothesis.evidence_ids), 3)
        self.assertIn("GC 停顿", report.summary)
        self.assertNotIn("GC 停顿", "".join(facts(report)))
        self.assertNotIn("raw-marker", report.model_dump_json())
        restored = await investigate(pair, diagnosis_id="jvm", catalog=CATALOG, store=store)
        self.assertEqual(restored, report)

    async def test_foreign_or_baseline_only_references_do_not_support_hypothesis(self):
        for ref in ("foreign", "baseline"):

            async def planner(ctx, tokens, ref=ref):
                if len(ctx.results) > 2:
                    return decide()
                source = ctx.results[0].observation.evidence_refs[0] if ref == "baseline" else ref
                return decide(
                    call("propose_hypothesis", explanation="无法核实", evidence_ids=[source])
                )

            report = await investigate(
                sample(), diagnosis_id="invalid", catalog=CATALOG, model=planner
            )
            self.assertIsNone(report.hypothesis)
            self.assertNotIn("无法核实", report.summary)
            self.assertEqual(report.stop_reason, "model_finished")

    async def test_unregistered_signals_rejected_before_io(self):
        loader = AsyncMock()
        tools = ReadOnlyTools("d", sample(), catalog=CATALOG, loader=loader)
        for name, params in [
            ("query_gauge", {"metric": "private"}),
            ("search_logs", {"event_type": "private", "limit": 1}),
        ]:
            with self.assertRaises(ValueError):
                await tools.call(name, dict(service="orders", window="incident", **params))
        loader.assert_not_awaited()
