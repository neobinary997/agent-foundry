import json
from collections.abc import Callable
from dataclasses import replace
from unittest.mock import patch

from agent_foundry.channels.adapters import AuthenticatedMessage
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.framework.interfaces.runtime import Request
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.provider_contract import CONFIG
from tests.integration.test_channel_connections import Task
from tests.integration.test_feishu_transport import Socket, payload
from tests.mock_accounts import configure_agent
from tests.web_client import WebHttpCase


class WebFeishuRevisionTests(WebHttpCase):
    channel_key = b"k" * 32
    retain_messages = True
    retain_native_history = True

    def setUp(self) -> None:
        self.tasks: list[Task] = []
        self.sockets: dict[str, Socket] = {}
        self.sent: list[str] = []
        self.channel_options = ChannelOptions(schedule=self.schedule)
        self.enterContext(
            patch("agent_foundry.channels.feishu.transport.SdkSocket", side_effect=self.connect)
        )
        https = self.enterContext(patch("http.client.HTTPSConnection"))
        response = https.return_value.getresponse.return_value
        response.status = 200

        def request(method: str, url: str, body: bytes, headers: dict[str, str]) -> None:
            if not url.endswith("/internal"):
                self.sent.append(json.loads(json.loads(body)["content"])["text"])
            response.read.return_value = (
                b'{"code":0,"tenant_access_token":"synthetic"}'
                if url.endswith("/internal")
                else b'{"code":0,"data":{"message_id":"sent"}}'
            )

        https.return_value.request.side_effect = request
        super().setUp()
        self.requests: list[Request] = []
        self.engine = SimulatedRuntime(observe_request=self.requests.append)
        self.app.runtimes.register("report", self.engine)
        self.d1 = configure_agent(self.app, "report", CONFIG)

    def schedule(self, delay: float, run: Callable[[], None]) -> Task:
        task = Task(delay, run)
        self.tasks.append(task)
        return task

    def connect(self, app_id: str, secret: str) -> Socket:
        socket = Socket()
        self.sockets[app_id] = socket
        return socket

    def test_rebinding_preserves_old_sessions_and_other_instance(self) -> None:
        self.request("/api/login", {"account": "admin"})
        ids = []
        for name in ("app-X", "app-Y"):
            status, result = self.request(
                "/api/channel-instances/create",
                {
                    "name": name,
                    "channel": "feishu",
                    "application_id": name,
                    "method": "websocket",
                    "credentials": {"app_secret": "synthetic"},
                },
            )
            self.assertEqual(status, 200)
            instance = result["instance"]
            assert isinstance(instance, dict)
            key = str(instance["instance_id"])
            ids.append(key)
            self.assertEqual(
                self.request(
                    "/api/channel-instances/bind-target",
                    {
                        "instance_id": key,
                        "agent_id": self.d1.agent_id,
                        "version": self.d1.version,
                    },
                )[0],
                200,
            )
            self.assertEqual(
                self.request(
                    "/api/channel-mappings/bind",
                    {
                        "instance_id": key,
                        "external_id": "ou-tester",
                        "account": "tester",
                    },
                )[0],
                200,
            )
            self.assertEqual(
                self.request(
                    "/api/channel-instances/enable",
                    {
                        "instance_id": key,
                        "revision": instance["revision"],
                        "enabled": True,
                    },
                )[0],
                200,
            )
            self.tasks.pop(0).run()

        x_socket, y_socket = self.sockets["app-X"], self.sockets["app-Y"]
        x = AuthenticatedMessage("app-X", "ou-tester", "chat", "e1", "m1", "首问")
        y = replace(x, application_id="app-Y")
        x_socket.receive(payload(x))
        x_socket.receive(payload(replace(x, event_id="e2", text="旧追问")))

        self.request("/api/login", {"account": "tester"})

        def new_session_id(*known: str) -> str:
            status, catalog = self.request("/api/history/sessions", {})
            self.assertEqual(status, 200)
            sessions = catalog["sessions"]
            assert isinstance(sessions, list)
            (new_id,) = {str(row["session_id"]) for row in sessions}.difference(known)
            return new_id

        x_id = new_session_id()
        y_socket.receive(payload(y))
        y_id = new_session_id(x_id)

        def detail(session_id: str, version: int, questions: list[str]) -> list[object]:
            status, data = self.request("/api/history/detail", {"session_id": session_id})
            self.assertEqual(status, 200)
            self.assertEqual(
                (data["session_id"], data["agent_id"], data["version"]),
                (session_id, self.d1.agent_id, version),
            )
            runs, messages = data["runs"], data["messages"]
            assert isinstance(runs, list) and isinstance(messages, list)
            self.assertEqual(len(runs), len(questions))
            self.assertEqual(len({r["request_id"] for r in runs}), len(questions))
            self.assertTrue(all(r["status"] == "COMPLETED" for r in runs))
            self.assertEqual(
                [m["body"] for m in messages], [body for q in questions for body in (q, "合成回复")]
            )
            self.assertEqual(
                [m["sequence"] for m in messages], list(range(1, 2 * len(questions) + 1))
            )
            self.assertEqual(
                [m["run_id"] for m in messages], [r["run_id"] for r in runs for _ in range(2)]
            )
            return runs

        original = detail(x_id, self.d1.version, ["首问", "旧追问"])
        detail(y_id, self.d1.version, ["首问"])
        self.request("/api/login", {"account": "admin"})
        status, saved = self.request(
            "/api/agents/save",
            {
                "agent_id": self.d1.agent_id,
                "version": self.d1.version,
                "instructions": "新版",
                "engine": "report",
            },
        )
        self.assertEqual(status, 200)
        version = int(str(saved["version"]))
        self.assertGreater(version, self.d1.version)
        status, target = self.request("/api/channel-instances/target", {"instance_id": ids[0]})
        self.assertEqual(status, 200)
        binding = target["target"]
        assert isinstance(binding, dict)
        self.assertEqual(binding["version"], self.d1.version)
        x_socket.receive(payload(replace(x, event_id="before-bind", text="/new 改绑前")))
        self.request("/api/login", {"account": "tester"})
        pending_id = new_session_id(x_id, y_id)
        detail(pending_id, self.d1.version, ["改绑前"])
        self.request("/api/login", {"account": "admin"})
        self.assertEqual(
            self.request(
                "/api/channel-instances/bind-target",
                {
                    "instance_id": ids[0],
                    "agent_id": self.d1.agent_id,
                    "version": version,
                },
            )[0],
            200,
        )
        self.assertIs(self.sockets["app-X"], x_socket)
        self.assertIs(self.sockets["app-Y"], y_socket)

        x_socket.receive(payload(replace(x, event_id="e3", text="/new 新会话")))
        x_socket.receive(payload(replace(x, event_id="e4", text=f"/continue {x_id} 旧版追问")))
        y_socket.receive(payload(replace(y, event_id="e5", text="Y追问")))
        self.request("/api/login", {"account": "tester"})
        old_detail = detail(x_id, self.d1.version, ["首问", "旧追问", "旧版追问"])
        self.assertEqual(old_detail[:2], original)
        detail(y_id, self.d1.version, ["首问", "Y追问"])
        status, catalog = self.request("/api/history/sessions", {})
        self.assertEqual(status, 200)
        rows = catalog["sessions"]
        assert isinstance(rows, list)
        self.assertEqual(len(rows), 4)
        new_id = next(str(row["session_id"]) for row in rows if row["version"] == version)
        detail(new_id, version, ["新会话"])
        self.assertEqual(self.engine.call_count, 7)

        sent = len(self.sent)
        x_socket.receive(payload(replace(x, event_id="e6", text=f"/continue {y_id} 跨渠道")))
        self.assertEqual(len(self.sent), sent)
        self.assertEqual(self.engine.call_count, 7)
        native = next(
            r.native_session_id
            for r in self.requests
            if r.session_id == x_id and r.native_session_id is not None
        )
        assert native is not None
        self.engine.set_native_history(x_id, native, available=False)
        x_socket.receive(payload(replace(x, event_id="e7", text=f"/continue {x_id} 历史丢失")))
        self.assertEqual(self.engine.call_count, 7)
        self.assertEqual(len(self.sent), sent + 1)
        self.assertIn("/new", self.sent[-1])
        self.assertNotIn("历史丢失", self.sent[-1])
        request_id = self.sent[-1].split("参考编号：")[1]
        self.request("/api/login", {"account": "auditor"})
        status, audit = self.request("/api/audit/query", {"request_id": request_id})
        self.assertEqual(status, 200)
        records = audit["records"]
        assert isinstance(records, list)
        self.assertTrue(all(r["run_id"] is None for r in records))
        self.assertIn(
            ("channel.access", ids[0], "history_unavailable"),
            [(r["action"], r["target_id"], r["reason_code"]) for r in records],
        )
        self.request("/api/login", {"account": "tester"})
        self.assertEqual(self.request("/api/history/sessions", {})[1]["sessions"], rows)
        detail(x_id, self.d1.version, ["首问", "旧追问", "旧版追问"])
        self.assertIs(self.sockets["app-X"], x_socket)
        self.assertIs(self.sockets["app-Y"], y_socket)
