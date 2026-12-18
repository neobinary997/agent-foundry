import unittest
from datetime import UTC, datetime, timedelta

from opspilot.catalog import Catalog, Service, Target
from opspilot.diagnosis.investigate import investigate
from opspilot.diagnosis.models import Replay, Snapshot

B = Target(service="billing", environment="test", instance="billing-1")
CONFIG = Service(target=B, receiver="finance", slow_ms=150)
CAT = Catalog(entries=(CONFIG,))


def sample(target=B):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    elapsed = timedelta(seconds=60)
    events = [
        {
            "service": B.service,
            "environment": env,
            "instance": instance,
            "event": "slow_sql",
            "timestamp": start.isoformat(),
            "ms": 200,
            "request_id": "same",
        }
        for env, instance in (("test", "billing-1"), ("dev", "billing-1"), ("test", "billing-2"))
    ]
    return Replay(
        target=target,
        baseline=Snapshot(start=start - elapsed, end=start),
        incident=Snapshot(start=start, end=start + elapsed, events=events),
    )


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_threshold_and_isolation(self):
        report = await investigate(sample(), diagnosis_id="billing", catalog=CAT)
        self.assertEqual(report.target, B)
        self.assertEqual([f.kind for f in report.findings], ["slow_sql"])
        self.assertNotIn("orders", report.model_dump_json())
        strict = Catalog(entries=(CONFIG.model_copy(update={"slow_ms": 300}),))
        other = await investigate(sample(), diagnosis_id="strict", catalog=strict)
        self.assertFalse(other.findings)

    async def test_concurrent_services_routes_and_access(self):
        import asyncio
        import tempfile
        from unittest.mock import Mock

        import httpx
        from opspilot.alerts.pipeline import Pipeline, create_app
        from opspilot.catalog import DEFAULT_SERVICE, ORDERS
        from opspilot.queue import DiagnosisQueue
        from opspilot.queue import metadata as queue_metadata
        from opspilot.sessions import Identity, metadata
        from sqlalchemy import create_engine

        folder = self.enterContext(tempfile.TemporaryDirectory())
        engine = create_engine(f"sqlite:///{folder}/db")
        self.addCleanup(engine.dispose)
        metadata.create_all(engine)
        queue_metadata.create_all(engine)
        now = sample().incident.end
        queue = DiagnosisQueue(engine, clock=lambda: now)
        other = B.model_copy(update={"instance": "billing-2"})
        replica = CONFIG.model_copy(
            update={"target": other, "receiver": "finance-2", "slow_ms": 300}
        )
        catalog = Catalog(entries=(DEFAULT_SERVICE, CONFIG, replica))
        bots = {entry.receiver: Mock() for entry in catalog.entries}
        for name, bot in bots.items():
            bot.send.return_value = name
        calls = []

        async def load(window):
            calls.append(window.target)
            events = (
                [
                    {
                        **target.model_dump(),
                        "request_id": "shared",
                        "event": "slow_sql",
                        "ms": ms,
                        "timestamp": window.start.isoformat(),
                    }
                    for target, ms in (
                        (B, 200),
                        (other, 250),
                        (ORDERS, 50),
                        (B.model_copy(update={"environment": "dev"}), 900),
                    )
                ]
                if window.end == now
                else []
            )
            return Snapshot(
                start=window.start,
                end=window.end,
                requests=200,
                p99_ms=5,
                error_rate=0,
                events=events,
            )

        pipe = Pipeline(
            engine,
            bots,
            catalog=catalog,
            subject="alice",
            base_url="https://test",
            clock=lambda: now,
            queue=queue,
            loader=load,
        )
        users = {
            target.key: Identity("alice", "web", frozenset({target.service}), frozenset({target}))
            for target in (B, ORDERS, other)
        }
        app = create_app(pipe, "test", users)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ) as api:

            def auth(key):
                return {"Authorization": f"Bearer {key}"}

            pair = {
                phase: getattr(sample(), phase).model_dump(mode="json", include={"start", "end"})
                for phase in ("baseline", "incident")
            }
            data = {
                "pair": pair,
                "request_id": "id",
                "event_id": "event",
                "service": "billing",
                "environment": "test",
                "instance": other.instance,
            }
            denied = await api.post("/diagnoses", json=data, headers=auth(B.key))
            self.assertEqual(denied.status_code, 403)
            self.assertFalse(calls)
            manual = (
                (await api.post("/diagnoses", json=data, headers=auth(other.key)))
                .raise_for_status()
                .json()
            )
            self.assertEqual(manual["report"]["target"], other.model_dump())
            self.assertEqual(calls, [other, other])
            path = "/reports/" + manual["diagnosis_id"]
            self.assertEqual((await api.get(path, headers=auth(B.key))).status_code, 404)
            self.assertIn(other.key, (await api.get(path, headers=auth(other.key))).text)
            calls.clear()
            for entry in (CONFIG, DEFAULT_SERVICE, replica, CONFIG):
                event = {
                    "labels": {
                        **entry.target.model_dump(),
                        "alertname": "pool",
                        "severity": "critical",
                    },
                    "startsAt": now.isoformat(),
                    "status": "firing",
                    "fingerprint": "same",
                }
                body = {"version": "4", "receiver": entry.receiver, "alerts": [event]}
                response = await api.post("/webhooks/alertmanager", json=body, headers=auth("test"))
                self.assertEqual(response.raise_for_status().json()["forwarded"], 1)
            self.assertEqual(len(queue.jobs("queued")), 3)
            self.assertEqual(
                [j.diagnosis_id for j in queue.jobs("completed")], [manual["diagnosis_id"]]
            )
            await pipe.tick()
            await asyncio.gather(*pipe.tasks)
            await pipe.tick()
            await pipe.deliver()
            self.assertCountEqual(calls, [B, B, ORDERS, ORDERS, other, other])
            self.assertEqual(len(queue.jobs("completed")), 4)
            for entry in catalog.entries:
                bot = bots[entry.receiver]
                self.assertEqual(bot.send.call_count, 2)
                card = bot.send.call_args.args[-1]
                self.assertIn(entry.target.key, card.text)
                key = bot.send.call_args.args[0]
                report = queue.get(key).report
                self.assertEqual(report["target"], entry.target.model_dump())
                self.assertEqual(
                    [f["kind"] for f in report["findings"]],
                    ["slow_sql"] if entry.target == B else [],
                )
                self.assertTrue(report["observations"])
                for observation in report["observations"]:
                    self.assertEqual(observation["instance"], entry.target.instance)
                if entry.target == other:
                    self.assertEqual(report["outcome"], manual["report"]["outcome"])
                    self.assertEqual(report["findings"], manual["report"]["findings"])
                for foreign in users.keys() - {entry.target.key}:
                    self.assertEqual(
                        (await api.get(card.url, headers=auth(foreign))).status_code, 404
                    )
                    self.assertEqual(
                        (await api.get("/diagnoses/" + key, headers=auth(foreign))).status_code, 404
                    )
                self.assertIn(
                    entry.target.title,
                    (await api.get(card.url, headers=auth(entry.target.key))).text,
                )

    async def test_cache_and_target_cannot_cross_scopes(self):
        from opspilot.diagnosis.readonly import ReadOnlyTools
        from opspilot.runtime import MemoryStore

        store = MemoryStore()
        other = B.model_copy(update={"environment": "other"})
        catalog = Catalog(entries=(CONFIG, CONFIG.model_copy(update={"target": other})))
        await investigate(sample(), diagnosis_id="same", catalog=catalog, store=store)
        calls = []

        async def load(phase):
            calls.append(phase)
            return sample().incident

        with self.assertRaises(ExceptionGroup) as caught:
            await investigate(
                sample(other), diagnosis_id="same", catalog=catalog, store=store, loader=load
            )
        self.assertIn("different task", repr(caught.exception))
        tools = ReadOnlyTools("same", sample(), catalog=catalog, loader=load)
        for invalid in (
            {"service": "other"},
            {"service": "billing", "instance": "bad"},
            {"service": "billing", "url": "http://test"},
        ):
            with self.assertRaises(ValueError):
                await tools.call("inspect_pool", {"window": "incident", **invalid})
        self.assertFalse(calls)

    async def test_mapped_metrics_and_local_urls(self):
        import json
        from unittest.mock import patch

        from opspilot.diagnosis.lab import apply_logs, apply_series, load, log_selector, selector
        from opspilot.diagnosis.models import ScopedWindow

        config = CONFIG.model_copy(
            update={"metric_prefix": "payment", "log_service": "ledger", "pool_prefix": "db_pool"}
        )
        row = sample().incident
        self.assertIn("payment_sql_seconds_bucket", selector(config))
        self.assertIn('service="ledger"', log_selector(config))
        data = [
            {
                "metric": {
                    "job": "billing",
                    "node": B.instance,
                    "environment": env,
                    "__name__": "db_pool_active",
                },
                "values": [[row.start.timestamp(), v]],
            }
            for env, v in (("test", 3), ("dev", 99))
        ]
        apply_series(row, data, config)
        self.assertEqual(row.active, 3)
        event = {
            **B.model_dump(),
            "service": "ledger",
            "timestamp": row.start.isoformat(),
            "event": "request",
            "status": 200,
            "ms": 40,
        }
        apply_logs(
            row,
            [
                {
                    "values": [
                        ["0", json.dumps(event)],
                        ["1", json.dumps({**event, "environment": "dev"})],
                    ]
                }
            ],
            config,
        )
        self.assertEqual(row.requests, 1)
        self.assertEqual(row.events[-1]["service"], "billing")
        with patch("opspilot.integrations.telemetry.httpx.AsyncClient") as client:
            with self.assertRaises(ValueError):
                await load(
                    ScopedWindow(start=row.start, end=row.end, target=B),
                    catalog=CAT,
                    prometheus_url="https://test.invalid",
                )
            client.assert_not_called()

    async def test_capabilities_are_enforced(self):
        from opspilot.diagnosis.investigate import query
        from opspilot.diagnosis.readonly import ReadOnlyTools
        from opspilot.runtime import Decision

        catalog = Catalog(
            entries=(CONFIG.model_copy(update={"capabilities": frozenset({"slow_sql"})}),)
        )
        tools = ReadOnlyTools("d", sample(), catalog=catalog)
        with self.assertRaises(ValueError):
            await tools.call("inspect_pool", query("pool", target=B).arguments)
        contexts = []

        async def model(ctx, tokens):
            contexts.append(ctx)
            return Decision(calls=(query("slow_sql", target=B),), input_tokens=1, output_tokens=1)

        report = await investigate(sample(), diagnosis_id="d", model=model, catalog=catalog)
        self.assertTrue(contexts)
        self.assertNotIn("inspect_pool", contexts[0].tools)
        self.assertIn(B.key, contexts[0].task.objective)
        self.assertEqual(contexts[0].pending_checks, ("slow_sql",))
        self.assertNotIn("pool", report.checked)
