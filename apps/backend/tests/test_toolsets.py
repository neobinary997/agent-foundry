import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

from opspilot.agent.investigator import investigate
from opspilot.config.catalog import ORDERS, Catalog, Service
from opspilot.evidence.models import Replay, Snapshot, Window
from opspilot.evidence.observations import ToolEvidence
from opspilot.runtime import Call, Decision, Limits, MemoryStore
from opspilot.tools import ScopedQuery, Toolset
from opspilot.tools.readonly import ReadOnlyTools
from opspilot.tools.registry import registry


def catalog(*names):
    return Catalog(
        entries=(Service(target=ORDERS, receiver="dev", capabilities=frozenset(), toolsets=names),)
    )


def replay():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    minute = timedelta(minutes=1)
    return Replay(
        baseline=Snapshot(start=now - minute, end=now),
        incident=Snapshot(start=now, end=now + minute, requests=100),
    )


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_does_not_advertise_disabled_capabilities(self):
        service = Service(target=ORDERS, receiver="dev", capabilities=frozenset())
        tools = ReadOnlyTools("d", replay(), catalog=Catalog(entries=(service,)))
        self.assertEqual(
            {item.name for item in await tools.list_tools()}, {"query_metrics", "search_logs"}
        )

    async def test_discovery_and_execution_use_same_permissions(self):
        cat = catalog("snapshot")
        loader = AsyncMock()
        source = ReadOnlyTools("d", replay(), catalog=cat, loader=loader)
        mcp = {item.name: item.inputSchema for item in await source.list_tools()}
        async with registry("d", replay(), cat, loader) as tools:
            for name, field, value in [
                ("query_metrics", "metric_set", "sql"),
                ("search_logs", "event_type", "pool"),
            ]:
                runtime = tools[name].schema()["properties"][field]["enum"]
                self.assertEqual(runtime, mcp[name]["properties"][field]["enum"])
                self.assertNotIn(value, runtime)
                args = {"service": "orders", "window": "incident", field: value}
                if name == "search_logs":
                    args["limit"] = 1
                self.assertIsNone(tools[name].prepare(Call(id="bad", name=name, arguments=args)))
                with self.assertRaises(ValueError):
                    await source.call(name, args)
        loader.assert_not_awaited()


class Probe(ScopedQuery):
    sample: int


def probe(**changes):
    return Call(
        id="probe",
        name="read_probe",
        arguments={"service": "orders", "window": "incident", "sample": 1, **changes},
    )


def decision(*calls):
    return Decision(calls=calls, input_tokens=1, output_tokens=1)


async def read(scope, name, args):
    return ToolEvidence(
        diagnosis_id=scope.diagnosis_id,
        evidence_id="probe-1",
        source=name,
        target=scope.target,
        instance=scope.target.instance,
        phase=args.window,
        window=Window(start=scope.start, end=scope.end),
        status="success",
        summary="synthetic observation",
        values={"sample": args.sample},
    )


class ToolsetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.reader = AsyncMock(side_effect=read)
        self.provider = Toolset("probes", {"read_probe": Probe}, self.reader)
        self.store = MemoryStore()
        self.catalog = catalog("snapshot", "probes")

    async def run_probe(self, model, **kwargs):
        return await investigate(
            replay(),
            diagnosis_id="d",
            catalog=self.catalog,
            toolsets=(self.provider,),
            model=model,
            store=self.store,
            **kwargs,
        )

    async def test_discovery_and_permissions(self):
        restricted = Toolset(
            "restricted", {"private_probe": Probe}, self.reader, requires=frozenset({"pool"})
        )
        async with registry(
            "d", replay(), self.catalog, toolsets=(self.provider, restricted)
        ) as tools:
            self.assertEqual(
                set(tools), {"query_metrics", "search_logs", "read_probe", "propose_hypothesis"}
            )
            self.assertIn("sample", tools["read_probe"].schema()["required"])
        self.catalog = catalog("snapshot")
        report = await self.run_probe(AsyncMock(side_effect=[decision(probe()), decision()]))
        self.assertTrue(any(e.tool == "read_probe" and e.status == "denied" for e in report.trace))
        self.reader.assert_not_awaited()

    async def test_disabled_snapshot_never_loads(self):
        self.catalog = catalog("probes")
        loader = AsyncMock()
        model = AsyncMock(side_effect=[decision(probe()), decision()])
        await self.run_probe(model, loader=loader)
        self.assertEqual(
            set(model.await_args_list[0].args[0].tools), {"read_probe", "propose_hypothesis"}
        )
        loader.assert_not_awaited()
        self.reader.assert_awaited_once()

    async def test_conflicts_include_disabled_tools(self):
        for duplicate in [
            Toolset("other", {"read_probe": Probe}, read),
            Toolset("other", {"inspect_pool": Probe}, read),
            Toolset("probes", {"new_probe": Probe}, read),
        ]:
            with self.assertRaisesRegex(ValueError, "duplicate"):
                async with registry(
                    "d", replay(), self.catalog, toolsets=(self.provider, duplicate)
                ):
                    self.fail("duplicate accepted")

    async def test_invalid_scope_and_arguments_never_reach_provider(self):
        for args in [
            {"service": "billing"},
            {"instance": "orders-2"},
            {"environment": "prod"},
            {"sample": "1"},
        ]:
            self.store = MemoryStore()
            report = await self.run_probe(
                AsyncMock(side_effect=[decision(probe(**args)), decision()])
            )
            self.assertTrue(
                any(
                    e.tool == "read_probe" and e.status in {"invalid_argument", "error"}
                    for e in report.trace
                )
            )
        self.reader.assert_not_awaited()

    async def test_foreign_evidence_is_not_published(self):
        for field, value in [
            ("diagnosis_id", "other"),
            ("source", "inspect_pool"),
            ("phase", "baseline"),
            ("target", ORDERS.model_copy(update={"environment": "other"})),
            ("instance", "other"),
            ("window", replay().baseline),
        ]:
            self.store = MemoryStore()

            async def foreign(scope, name, args, field=field, value=value):
                return (await read(scope, name, args)).model_copy(update={field: value})

            self.reader.side_effect = foreign
            model = AsyncMock(side_effect=[decision(probe()), decision()])
            report = await self.run_probe(model)
            self.assertNotIn("synthetic observation", model.await_args.args[0].model_dump_json())
            self.assertNotIn("probe-1", report.model_dump_json())
            self.assertTrue(
                any(e.tool == "read_probe" and e.status == "error" for e in report.trace)
            )

    async def test_timeout_consumes_shared_budget(self):
        async def slow(*args):
            await asyncio.sleep(5)

        self.reader.side_effect = slow
        report = await self.run_probe(
            AsyncMock(return_value=decision(probe())), limits=Limits(calls=4, tool_timeout=0.3)
        )
        self.assertEqual(self.reader.await_count, 2)
        self.assertEqual(report.stop_reason, "budget_exhausted")
        self.assertEqual((await self.store.load("d")).calls_used, 4)
        self.assertTrue(any(e.tool == "read_probe" and e.status == "timeout" for e in report.trace))

    async def test_resume_reuses_evidence_and_original_budget(self):
        class Capture(MemoryStore):
            async def save(self, state):
                await super().save(state)
                if (
                    state.phase == "decide"
                    and len(state.history) == 3
                    and not state.reserved_tokens
                ):
                    self.saved = self.snapshots["d"]

        self.store = Capture()
        await self.run_probe(
            AsyncMock(side_effect=[decision(probe()), decision()]), limits=Limits(calls=5)
        )
        self.store.snapshots["d"] = self.store.saved
        model = AsyncMock()
        revoked = await investigate(
            replay(),
            diagnosis_id="d",
            catalog=catalog("snapshot"),
            model=model,
            store=self.store,
            toolsets=(self.provider,),
        )
        model.assert_not_awaited()
        self.assertEqual(revoked.stop_reason, "tool_access_changed")
        self.store.snapshots["d"] = self.store.saved
        propose = Call(
            id="proposal",
            name="propose_hypothesis",
            arguments={"explanation": "探针异常待核实", "evidence_ids": ["probe-1"]},
        )
        report = await self.run_probe(AsyncMock(side_effect=[decision(probe()), decision(propose)]))
        self.reader.assert_awaited_once()
        self.assertEqual(report.hypothesis.evidence_ids, ["probe-1"])
        state = await self.store.load("d")
        self.assertEqual((state.calls_used, state.limits.calls), (4, 5))
        self.assertTrue(any(e.cached and e.tool == "read_probe" for e in report.trace))
