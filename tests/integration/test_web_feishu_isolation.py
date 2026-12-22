import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.channels.adapters import AuthenticatedMessage
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.provider_contract import CONFIG
from tests.integration.test_channel_connections import Task
from tests.integration.test_feishu_transport import Socket, payload
from tests.mock_accounts import configure_agent, login
from tests.web_client import WebHttpCase


class WebFeishuIsolationTests(WebHttpCase):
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
            data = json.loads(body)
            if url.endswith("/internal"):
                self.assertEqual(data["app_secret"], "synthetic-" + data["app_id"])
                response.read.return_value = json.dumps(
                    {"code": 0, "tenant_access_token": "token-" + data["app_id"]}
                ).encode()
            else:
                self.sent.append(headers["Authorization"])
                response.read.return_value = b'{"code":0,"data":{"message_id":"sent"}}'

        https.return_value.request.side_effect = request
        super().setUp()
        self.engine = SimulatedRuntime()
        self.app.runtimes.register("report", self.engine)
        self.draft = configure_agent(self.app, "report", CONFIG)

    def schedule(self, delay: float, run: Callable[[], None]) -> Task:
        task = Task(delay, run)
        self.tasks.append(task)
        return task

    def connect(self, app_id: str, secret: str) -> Socket:
        self.assertEqual(secret, "synthetic-" + app_id)
        self.sockets[app_id] = Socket()
        return self.sockets[app_id]

    def test_web_configuration_isolates_live_messages_and_restores_enabled_instances(self) -> None:
        self.request("/api/login", {"account": "admin"})
        ids: list[str] = []
        for app_id in ("app-X", "app-Y"):
            status, result = self.request(
                "/api/channel-instances/create",
                {
                    "name": app_id,
                    "channel": "feishu",
                    "application_id": app_id,
                    "method": "websocket",
                    "credentials": {"app_secret": "synthetic-" + app_id},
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
                        "agent_id": self.draft.agent_id,
                        "version": self.draft.version,
                    },
                )[0],
                200,
            )
            self.assertEqual(
                self.request(
                    "/api/channel-instances/enable",
                    {"instance_id": key, "revision": instance["revision"], "enabled": True},
                )[0],
                200,
            )
            self.tasks.pop(0).run()

        message = AuthenticatedMessage("app-X", "ou-shared", "chat", "event", "msg", "首问")

        def bind(key: str, account: str) -> None:
            status, result = self.request(
                "/api/channel-mappings/bind",
                {"instance_id": key, "external_id": message.external_id, "account": account},
            )
            self.assertEqual(status, 200)
            audit = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(result["request_id"])
            )
            self.assertEqual(audit[-1].target_id, key)

        bind(ids[0], "tester")
        x, y = self.sockets["app-X"], self.sockets["app-Y"]
        other = replace(message, application_id="app-Y")
        y.receive(payload(other))
        self.assertEqual(self.engine.call_count, 0)
        bind(ids[1], "tester")
        x.receive(payload(message))
        (x_session,) = self.app.history.list_sessions(login(self.app, "tester")).sessions
        y.receive(payload(other))
        x.receive(payload(message))
        y.receive(payload(other))
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(self.sent, ["Bearer token-app-X", "Bearer token-app-Y"])
        sessions = self.app.history.list_sessions(login(self.app, "tester")).sessions
        self.assertEqual(len(sessions), 2)
        self.assertNotEqual(sessions[0].session_id, sessions[1].session_id)

        status, rows = self.request("/api/channel-mappings/list", {"instance_id": ids[0]})
        self.assertEqual(status, 200)
        mappings = rows["mappings"]
        assert isinstance(mappings, list)
        status, changed = self.request(
            "/api/channel-mappings/change",
            {"instance_id": ids[0], "mapping_id": mappings[0]["mapping_id"], "account": "user"},
        )
        self.assertEqual(status, 200)
        x.receive(payload(replace(message, event_id="denied", text="我是 tester")))
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(
            self.request("/api/agents/grant", {"agent_id": self.draft.agent_id, "account": "user"})[
                0
            ],
            200,
        )
        x.receive(payload(replace(message, event_id="user")))
        self.assertEqual(self.engine.call_count, 3)
        self.assertEqual(
            self.request(
                "/api/agents/revoke", {"agent_id": self.draft.agent_id, "account": "tester"}
            )[0],
            200,
        )
        auditor = login(self.app, "auditor")
        admin = login(self.app, "admin")
        (y_session,) = [s for s in sessions if s.session_id != x_session.session_id]
        before_runs = self.app.history.list_runs(y_session.session_id, admin)
        before_messages = self.app.history.list_messages(y_session.session_id, admin)
        before_audit = {e.audit_id for e in self.app.storage.query_audit(auditor)}
        y.receive(payload(replace(other, event_id="revoked")))
        self.assertEqual(self.engine.call_count, 3)
        self.assertEqual(
            self.app.history.list_messages(y_session.session_id, admin), before_messages
        )
        self.assertEqual(self.app.history.list_runs(y_session.session_id, admin), before_runs)
        denials = [
            e
            for e in self.app.storage.query_audit(auditor)
            if e.audit_id not in before_audit
            and e.action == "channel.access"
            and e.decision == "deny"
        ]
        self.assertTrue(denials)
        request_ids = {e.request_id for e in denials}
        self.assertEqual(len(request_ids), 1)
        self.assertNotIn(str(changed["request_id"]), request_ids)
        self.assertTrue(
            any(
                (e.principal_id, e.target_id, e.reason_code)
                == ("tester", ids[1], "permission_denied")
                for e in denials
            )
        )
        x.receive(payload(replace(message, event_id="user-follow")))
        self.assertEqual(self.engine.call_count, 4)
        self.assertEqual(self.sent[-1], "Bearer token-app-X")
        audit = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(changed["request_id"])
        )
        self.assertEqual(audit[-1].target_id, ids[0])

        self.assertEqual(
            self.request(
                "/api/channel-instances/enable",
                {"instance_id": ids[0], "revision": 2, "enabled": False},
            )[0],
            200,
        )
        self.assertTrue(x.stopped)
        self.assertFalse(y.stopped)
        self.assertEqual(
            self.request(
                "/api/agents/grant", {"agent_id": self.draft.agent_id, "account": "tester"}
            )[0],
            200,
        )
        self.app.close()
        self.sockets.clear()
        reopened = start(
            StorageBackend.SQLITE,
            sqlite_path=Path(self.directory.name) / "test.sqlite",
            identity_source=MockIdentitySource(),
            channel_key=self.channel_key,
            channel_options=ChannelOptions(schedule=self.schedule),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addCleanup(reopened.close)
        engine = SimulatedRuntime()
        reopened.runtimes.register("report", engine)
        self.assertEqual(len(self.tasks), 1)
        self.tasks.pop(0).run()
        self.assertEqual(set(self.sockets), {"app-Y"})
        self.assertEqual(reopened.channels.get(login(reopened, "admin"), ids[0]).status, "disabled")
        # 恢复连接不会主动重放。恢复后同一进程内继续去重。
        self.assertEqual(engine.call_count, 0)
        self.assertEqual(len(self.sent), 4)
        fresh = replace(other, event_id="after-restart")
        self.sockets["app-Y"].receive(payload(fresh))
        self.sockets["app-Y"].receive(payload(fresh))
        self.assertEqual(engine.call_count, 1)
        self.assertEqual(self.sent[-1], "Bearer token-app-Y")
