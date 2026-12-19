import json
import tempfile
import unittest

import httpx
from opspilot.api.sessions import create_app
from opspilot.diagnosis.replay import replay
from opspilot.evidence.models import Window
from opspilot.notifications.dispatch import Feishu, Notice, Notifications
from opspilot.reports.render import Finding, VerifiedEvidence
from opspilot.sessions import Identity, metadata
from opspilot.sessions.storage import Diagnosis
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


class NotificationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine = create_engine(f"sqlite:///{temp.name}/test.db")
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        self.sent = []
        self.fail = False
        self.calls = 0
        self.status = "completed"

        def delivery(req):
            self.sent.append((req.method, req.url.path, json.loads(req.content)))
            return httpx.Response(
                200, json={"code": 1 if self.fail else 0, "data": {"message_id": "msg"}}
            )

        client = httpx.Client(
            base_url="https://example.invalid", transport=httpx.MockTransport(delivery)
        )
        self.addCleanup(client.close)
        self.transport = Feishu(client, "group")
        self.bot = Notifications(self.engine, self.transport, "https://reports.invalid")
        self.window = Window(start="2026-01-01T00:01:00Z", end="2026-01-01T00:02:00Z")
        self.users = {"test": Identity("a", "web", frozenset({"orders"}))}

    async def diagnose(self, pair, *, diagnosis_id, store):
        self.calls += 1
        report = await replay(pair, diagnosis_id=diagnosis_id, store=store)
        report.execution_status = self.status
        report.stop_reason = "deadline_exceeded" if self.status == "timeout" else "raw-error"
        report.outcome = "已定位阻塞点"
        report.findings = (
            Finding(
                conclusion="请求 private-id 下游调用超时",
                status="已确认",
                actions=("check_downstream",),
                evidence=(
                    VerifiedEvidence(diagnosis_id=diagnosis_id, evidence_id="E", summary="raw-log"),
                ),
            ),
        )
        report.summary = "已定位阻塞点 <script>raw-log</script>"
        report.gaps = ["SQL 数据缺失"]
        return report

    def client(self):
        app = create_app(self.engine, self.users, self.diagnose)
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://test",
            headers={"Authorization": "Bearer test"},
        )

    async def start(self, api):
        row = {"requests": 20, "error_rate": 0.5, "p99_ms": 600}
        pair = {
            "baseline": {**row, "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:01:00Z"},
            "incident": {**row, **self.window.model_dump(mode="json")},
        }
        res = await api.post(
            "/diagnoses",
            json={
                "pair": pair,
                "service": "orders",
                "request_id": self.status,
                "event_id": "alarm",
            },
        )
        key = res.json()["diagnosis_id"]
        return Notice(diagnosis_id=key, phase="started", severity="critical", window=self.window)

    async def test_historical_budget_stop_with_verified_finding(self):
        async with self.client() as api:
            event = await self.start(api)
            with Session(self.engine) as db, db.begin():
                row = db.get(Diagnosis, event.diagnosis_id)
                data = json.loads(row.report)
                data.update(execution_status="failed", stop_reason="budget_exhausted")
                data["observations"] = [
                    {
                        "source": "inspect_pool",
                        "phase": "incident",
                        "diagnosis_id": event.diagnosis_id,
                        "status": "success",
                        "values": {"timeouts": 29, "private": "raw-log"},
                    }
                ]
                data["gaps"] = [
                    "error_rate 上升，需补查连接池、SQL 与下游调用",
                    "慢查询缺少可复核证据，请补查同窗指标与日志",
                ]
                for item in data["evidence"]:
                    if item["evidence_id"] == "incident.error_rate":
                        item["value"] = 52 / 292
                row.report = json.dumps(data)
            for phase in ("started", "finished", "recovered"):
                self.assertEqual(
                    self.bot.publish(event.model_copy(update={"phase": phase})).status, "delivered"
                )
            card = json.loads(self.sent[-1][2]["content"])
            self.assertEqual(card["header"]["title"]["content"], "已恢复 · 初诊部分完成")
            page = (await api.get(f"/reports/{event.diagnosis_id}")).text
            self.assertIn("初诊部分完成", page)
            for view in (page, card["elements"][0]["text"]["content"]):
                for expected in (
                    "北京时间",
                    "08:01:00",
                    "17.81%",
                    "获取超时次数 29",
                    "执行预算耗尽",
                ):
                    self.assertIn(expected, view)
                self.assertNotIn("需补查连接池、SQL", view)
                self.assertNotIn("0.178082", view)

    async def test_recovered_then_terminal(self):
        async with self.client() as api:
            for status, title in (
                ("completed", "诊断完成"),
                ("failed", "诊断失败"),
                ("timeout", "诊断超时"),
            ):
                self.status = status
                event = await self.start(api)
                self.sent.clear()
                for phase in (
                    "aggregating",
                    "queued",
                    "started",
                    "started",
                    "recovered",
                    "finished",
                    "finished",
                ):
                    self.bot.publish(event.model_copy(update={"phase": phase}))
                self.assertEqual(
                    [x[:2] for x in self.sent],
                    [
                        ("POST", "/open-apis/im/v1/messages"),
                        ("PATCH", "/open-apis/im/v1/messages/msg"),
                        ("PATCH", "/open-apis/im/v1/messages/msg"),
                    ],
                )
                cards = [json.loads(x[2]["content"]) for x in self.sent]
                self.assertEqual(
                    [x["header"]["title"]["content"] for x in cards],
                    ["正在排查", "已恢复 · 正在排查", "已恢复 · " + title],
                )
                self.assertEqual(len(cards[0]["elements"]), 1)
                actions = cards[-1]["elements"][1]["actions"]
                self.assertEqual(len(actions), 1)
                self.assertEqual(actions[0]["text"]["content"], "查看完整报告")
                self.assertEqual(
                    actions[0]["url"], f"https://reports.invalid/reports/{event.diagnosis_id}"
                )
                text = cards[-1]["elements"][0]["text"]["content"]
                for token in (
                    "下游调用超时",
                    "SQL",
                    "600",
                    "待核实",
                    "建议",
                    "orders",
                    "critical",
                    event.diagnosis_id,
                ):
                    self.assertIn(token, text)
                for token in ("private-id", "raw-log", "raw-error"):
                    self.assertNotIn(token, text)
                if status != "completed":
                    self.assertIn("请人工接手", text)
                    self.assertIn("调查受阻", text)

    async def test_failed_delivery_page_and_retry(self):
        async with self.client() as api:
            event = await self.start(api)
            self.assertEqual(self.bot.publish(event).status, "delivered")
            self.fail = True
            self.assertEqual(
                self.bot.publish(event.model_copy(update={"phase": "finished"})).status,
                "retry_scheduled",
            )
            path = f"/reports/{event.diagnosis_id}"
            page = await api.get(path)
            self.assertEqual(page.status_code, 200)
            for token in (
                "orders",
                event.diagnosis_id,
                "2026-01-01T00:01:00+00:00",
                "已定位阻塞点",
                "incident.p99_ms",
                "600",
            ):
                self.assertIn(token, page.text)
            self.assertNotIn("<script>", page.text)
            self.assertIn("no-store", page.headers["cache-control"])
            self.users["test"] = Identity("b", "web", frozenset({"orders"}))
            self.assertEqual((await api.get(path)).status_code, 404)
            self.users.clear()
            self.assertEqual((await api.get(path)).status_code, 401)
            self.fail = False
            restarted = Notifications(self.engine, self.transport, "https://reports.invalid")
            self.assertEqual(restarted.retry(event.diagnosis_id).status, "delivered")
            self.assertEqual(restarted.retry(event.diagnosis_id).status, "ignored")
            self.assertEqual(self.sent[-1], self.sent[-2])
            self.assertEqual(self.calls, 1)

    async def test_reordered_events_keep_terminal_and_recovered_state(self):
        async with self.client() as api:
            event = await self.start(api)
            for phase in ("recovered", "finished", "started", "queue_timeout", "recovered"):
                self.bot.publish(event.model_copy(update={"phase": phase}))
            self.assertEqual(len(self.sent), 1)
            payload = self.sent[0][2]
            self.assertEqual(payload["msg_type"], "interactive")
            self.assertEqual(payload["receive_id"], "group")
            card = json.loads(payload["content"])
            self.assertTrue(card["config"]["update_multi"])
            self.assertEqual(card["header"]["title"]["content"], "已恢复 · 诊断完成")
            self.assertEqual(
                (
                    await api.get(f"/reports/{event.diagnosis_id}", headers={"Authorization": ""})
                ).status_code,
                401,
            )

    def test_queue_timeout_and_first_send_retry(self):
        event = Notice(
            diagnosis_id="Q", window=self.window, phase="queue_timeout", severity="warning"
        )
        self.fail = True
        self.assertEqual(self.bot.publish(event).status, "retry_scheduled")
        self.fail = False
        self.assertEqual(self.bot.retry("Q").status, "delivered")
        self.assertEqual(self.sent[-1], self.sent[-2])
        card = json.loads(self.sent[-1][2]["content"])
        self.assertEqual(card["header"]["title"]["content"], "排队超时")
        self.assertIn("人工接手", card["elements"][0]["text"]["content"])
        self.assertEqual(len(card["elements"]), 1)

    async def test_manual_runner_offline(self):
        from unittest.mock import patch

        from evals.runners.feishu import BASE, TestBot, authorize, run

        deliveries = []

        def mock(request):
            if request.url.path.endswith("/internal"):
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "fixture"})
            self.assertEqual(request.headers["authorization"], "Bearer fixture")
            deliveries.append((request.method, json.loads(json.loads(request.content)["content"])))
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "fixture"}})

        async def check(server):
            self.assertEqual([method for method, _ in deliveries], ["POST", "PATCH"])
            button = deliveries[-1][1]["elements"][-1]["actions"][0]
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=server.config.app), base_url=BASE
            ) as api:
                self.assertEqual((await api.get(button["url"])).status_code, 401)
                res = await api.get(button["url"], auth=("demo", "localtest"))
                self.assertEqual(res.status_code, 200)
                self.assertIn("连接获取受阻", res.text)

        with httpx.Client(
            base_url="https://open.feishu.cn", transport=httpx.MockTransport(mock)
        ) as client:
            authorize(client, "fixture", "fixture")
            with patch("uvicorn.Server.serve", check), patch("builtins.print"):
                await run(TestBot(client, "test"), "localtest")
