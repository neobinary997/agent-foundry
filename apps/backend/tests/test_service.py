import asyncio
import json
import os
import unittest
from contextlib import AsyncExitStack, chdir
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from opspilot import queue
from opspilot.bootstrap import build_app
from opspilot.config import Settings, read_settings
from opspilot.diagnosis.investigate import investigate, query
from opspilot.diagnosis.models import Replay
from opspilot.notifications.dispatch import Card
from opspilot.notifications.feishu import DevelopmentBot
from opspilot.sessions import metadata
from pydantic import ValidationError
from sqlalchemy import create_engine

ORDERS = Path(__file__).resolve().parents[3] / "evals/datasets/dev/orders.jsonl"
DEV = {
    "database_url": "postgresql+psycopg://postgres@127.0.0.1:12345/queue11_dev",
    "alert_webhook_secret": "a" * 32,
    "report_access_token": "b" * 32,
}


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        directory = self.enterContext(TemporaryDirectory())
        self.engine = create_engine(f"sqlite:///{directory}/test.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        queue.metadata.create_all(self.engine)
        self.enterContext(patch("opspilot.bootstrap.database", return_value=self.engine))
        self.enterContext(
            patch(
                "opspilot.alerts.pipeline.DiagnosisQueue",
                return_value=queue.DiagnosisQueue(self.engine, clock=lambda: datetime.now(UTC)),
            )
        )

    def test_precedence_and_errors(self):
        with TemporaryDirectory() as path, chdir(path):
            Path(".env").write_text(
                "LLM_TIMEOUT=7\n" + "".join(f"{k.upper()}={v}\n" for k, v in DEV.items())
            )
            self.assertEqual(read_settings().llm_timeout, 7)
            os.environ["LLM_TIMEOUT"] = "8"
            self.assertEqual(read_settings().llm_timeout, 8)
            self.assertNotIn(DEV["report_access_token"], repr(read_settings()))
            os.environ["LLM_TIMEOUT"] = "sensitive-value"
            with self.assertRaisesRegex(SystemExit, "LLM_TIMEOUT") as raised:
                read_settings()
            self.assertNotIn("sensitive-value", str(raised.exception))

    def test_invalid_settings(self):
        for overrides in [
            {"database_url": "postgresql+psycopg://db/production"},
            {"alert_webhook_secret": "short"},
            {"report_access_token": "a" * 32},
            {"llm_mode": "openai"},
            {"feishu_enabled": True},
            {"llm_mode": "openai", "llm_base_url": "https://example.org/v1"},
            {
                "llm_mode": "openai",
                "llm_base_url": "http://example.org",
                "llm_api_key": "x",
                "llm_model": "m",
            },
            {"prometheus_url": "http://external"},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                Settings(**(DEV | overrides))

    async def test_local_lifecycle(self):
        async with AsyncExitStack() as stack:
            with (
                patch("opspilot.bootstrap.AsyncOpenAI") as model,
                patch("opspilot.bootstrap.DevelopmentBot") as bot,
            ):
                app = await build_app(Settings(**DEV), stack)
                model.assert_not_called()
                bot.assert_not_called()
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as api,
            ):
                self.assertEqual((await api.get("/ready")).json()["model"], "offline")
                self.assertEqual((await api.get("/reports/x")).status_code, 401)
                auth = ("developer", DEV["report_access_token"])
                self.assertEqual((await api.get("/reports/x", auth=auth)).status_code, 404)
                self.assertEqual((await api.get("/diagnoses/x", auth=auth)).status_code, 401)
                self.assertEqual(
                    (await api.post("/webhooks/alertmanager", json={})).status_code, 401
                )

    async def test_shared_model(self):
        settings = Settings(
            **DEV,
            llm_mode="openai",
            llm_base_url="https://example.org/v1",
            llm_api_key="synthetic",
            llm_model="test-model",
            llm_timeout=8,
        )
        async with AsyncExitStack() as stack:
            api = stack.enter_context(patch("opspilot.alerts.application.diagnostic_app"))
            await build_app(settings, stack)
            model = api.call_args.kwargs["model"]
            self.assertEqual(model.model, "test-model")
            self.assertEqual(str(model.client.base_url), "https://example.org/v1/")
            self.assertEqual(model.client.timeout, 8)
        self.assertTrue(model.client.is_closed())

    async def test_provider_tool_then_failure(self):
        requests = []

        def provider(request):
            requests.append(request)
            if len(requests) > 1:
                return httpx.Response(503, json={"error": {"message": "synthetic-provider-secret"}})
            call = query("pool")
            return httpx.Response(
                200,
                json={
                    "id": "example",
                    "model": "test-model",
                    "created": 0,
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "tool_calls": [
                                    {
                                        "id": "tool-1",
                                        "type": "function",
                                        "function": {
                                            "name": call.name,
                                            "arguments": json.dumps(call.arguments),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 15, "total_tokens": 215},
                },
            )

        settings = Settings(
            **DEV,
            llm_mode="openai",
            llm_api_key="fake-key",
            llm_base_url="https://example.org/v1",
            llm_model="test-model",
        )
        rows = (await asyncio.to_thread(ORDERS.read_text)).splitlines()
        pair = Replay(baseline=json.loads(rows[0]), incident=json.loads(rows[1]))
        async with AsyncExitStack() as stack:
            api = stack.enter_context(patch("opspilot.alerts.application.diagnostic_app"))
            client = httpx.AsyncClient(transport=httpx.MockTransport(provider))
            with patch("opspilot.bootstrap.httpx") as http:
                http.AsyncClient.return_value = client
                await build_app(settings, stack)
            with self.assertLogs("uvicorn.error.opspilot") as logs:
                report = await investigate(
                    pair, diagnosis_id="smoke", model=api.call_args.kwargs["model"]
                )
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0].url.path, "/v1/chat/completions")
        self.assertEqual(requests[0].headers["authorization"], "Bearer fake-key")
        self.assertEqual(json.loads(requests[0].content)["model"], "test-model")
        self.assertTrue(any(e.call_id == "tool-1" and e.kind == "tool" for e in report.trace))
        self.assertTrue(any(e.kind == "fallback" for e in report.trace))
        self.assertIn("降级", report.summary)
        for marker in ("fake-key", "synthetic-provider-secret"):
            self.assertNotIn(marker, report.model_dump_json() + str(logs.output))

    def test_refresh(self):
        calls = []

        def handler(request):
            calls.append(request.url.path)
            if "tenant_access_token" in request.url.path:
                self.assertNotIn("authorization", request.headers)
                return httpx.Response(
                    200, json={"code": 0, "tenant_access_token": "test", "expire": 3600}
                )
            self.assertEqual(request.headers["Authorization"], "Bearer test")
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "one"}})

        with httpx.Client(
            base_url="https://open.feishu.cn", transport=httpx.MockTransport(handler)
        ) as client:
            bot = DevelopmentBot(client, "chat")
            bot.authorize("id", "secret")
            card = Card(title="test", text="test", url=None)
            message = bot.send("key", None, card)
            bot.expires_at = 0
            self.assertEqual(bot.send("key", message, card), "one")
            self.assertEqual(len(calls), 4)
