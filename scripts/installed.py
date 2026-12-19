"""Executed from stdin in a runtime-only environment by scripts.check installed."""

import asyncio
import sys
import unittest
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import httpx
import opspilot
from opspilot.bootstrap import build_app
from opspilot.config import Settings
from opspilot.config.catalog import DEFAULT_SERVICE, Catalog, Service, Target
from opspilot.evidence.models import Snapshot
from opspilot.migrations.runner import migrate
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateSchema


class InstalledProduct(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.assertTrue(
            Path(opspilot.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
        )
        for package in ("lab", "evals", "ruff", "mypy"):
            self.assertIsNone(find_spec(package))

    async def test_standalone(self):
        target = Target(service="billing", environment="test", instance="billing-1")
        catalog = Catalog(
            entries=(DEFAULT_SERVICE, Service(target=target, receiver="finance", slow_ms=150))
        )
        url = f"postgresql+psycopg://postgres@127.0.0.1:{PORT}/queue11_dev"
        settings = Settings(
            database_url=url,
            alert_webhook_secret="a" * 32,
            report_access_token="b" * 32,
            catalog=catalog,
        )
        engine = create_engine(
            url, execution_options={"schema_translate_map": {None: "opspilot_local"}}
        )
        self.addCleanup(engine.dispose)
        with engine.begin() as conn:
            conn.execute(CreateSchema("opspilot_local"))
            migrate(conn)

        start = datetime(2026, 1, 1, tzinfo=UTC)
        minute = timedelta(minutes=1)
        calls = []

        async def telemetry(window, **kwargs):
            calls.append(window.target)
            events = (
                [
                    {
                        **target.model_dump(),
                        "timestamp": start.isoformat(),
                        "event": "slow_sql",
                        "ms": 200,
                        "request_id": "same",
                    }
                ]
                if window.start == start
                else []
            )
            return Snapshot(
                start=window.start,
                end=window.end,
                requests=200,
                p99_ms=20,
                error_rate=0,
                events=events,
            )

        async with AsyncExitStack() as stack:
            with patch("opspilot.bootstrap.load", telemetry):
                app = await build_app(settings, stack)
            await stack.enter_async_context(app.router.lifespan_context(app))
            client = await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
            )
            self.assertEqual(
                (await client.get("/ready")).json(), {"status": "ready", "model": "offline"}
            )
            data = {
                **target.model_dump(),
                "request_id": "case",
                "event_id": "fixture",
                "pair": {
                    "baseline": {"start": (start - minute).isoformat(), "end": start.isoformat()},
                    "incident": {"start": start.isoformat(), "end": (start + minute).isoformat()},
                },
            }
            client.headers["Authorization"] = (
                "Bearer " + settings.report_access_token.get_secret_value()
            )
            async with asyncio.timeout(15):
                record = (await client.post("/diagnoses", json=data)).raise_for_status().json()
            self.assertEqual(calls, [target, target])
            self.assertEqual(record["report"]["target"], target.model_dump())
            self.assertEqual([f["kind"] for f in record["report"]["findings"]], ["slow_sql"])
            page = await client.get("/reports/" + record["diagnosis_id"])
            self.assertIn(target.key, page.raise_for_status().text)


if __name__ == "__main__":
    PORT = int(sys.argv.pop())
    unittest.main()
