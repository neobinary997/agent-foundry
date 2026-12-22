import json
from collections.abc import Callable, Mapping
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

    def audit_records(self, request_id: str | None = None) -> list[dict[str, object]]:
        self.assertEqual(self.request("/api/login", {"account": "auditor"})[0], 200)
        records: list[dict[str, object]] = []
        before: str | None = None
        while True:
            body: dict[str, str] = {}
            if request_id is not None:
                body["request_id"] = request_id
            if before is not None:
                body["before"] = before
            status, page = self.request("/api/audit/query", body)
            self.assertEqual(status, 200)
            rows = page["records"]
            assert isinstance(rows, list)
            records.extend(rows)
            cursor = page["next_before"]
            if cursor is None:
                break
            assert isinstance(cursor, str)
            before = cursor
        self.assertEqual(self.request("/api/login", {"account": "admin"})[0], 200)
        return records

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

    def test_configuration_audit_is_visible_only_to_auditor(self) -> None:
        self.request("/api/login", {"account": "admin"})

        def check(path: str, body: Mapping[str, object], action: str) -> dict[str, object]:
            status, result = self.request(path, dict(body))
            self.assertEqual(status, 200)
            rows = self.audit_records(str(result["request_id"]))
            matching = [row for row in rows if row["action"] == action]
            self.assertTrue(matching, rows)
            self.assertTrue(any(row["result"] == "success" for row in matching))
            self.assertTrue(any(row["decision"] == "allow" for row in rows))
            for row in matching:
                self.assertEqual(row["principal_id"], "admin")
                self.assertEqual(row["scope"], "development")
                self.assertTrue(row["occurred_at"])
                target = body.get("instance_id")
                if (
                    target is not None
                    and action.startswith("channel.")
                    and row["result"] == "success"
                ):
                    self.assertEqual(row["target_id"], target)
                if action == "bot.bind":
                    self.assertEqual(
                        row["target_id"], f"{target}:{body['agent_id']}:{body['version']}"
                    )
            return result

        check(
            "/api/models/save",
            {
                "name": "audit-model",
                "protocol": "responses",
                "model": "model-one",
                "endpoint": "https://model.invalid/v1",
                "credential_ref": "env:MODEL_TEST_KEY",
            },
            "provider.save",
        )
        create = {
            "name": "audit-channel",
            "channel": "feishu",
            "application_id": "app-X",
            "method": "websocket",
            "credentials": {"app_secret": "synthetic-app-X"},
        }
        result = check("/api/channel-instances/create", create, "channel.create")
        instance = result["instance"]
        assert isinstance(instance, dict)
        key = {"instance_id": instance["instance_id"], "revision": instance["revision"]}
        check(
            "/api/channel-instances/bind-target",
            {
                "instance_id": key["instance_id"],
                "agent_id": self.draft.agent_id,
                "version": self.draft.version,
            },
            "bot.bind",
        )
        status, draft = self.request(
            "/api/agents/draft", {"agent_id": self.draft.agent_id, "version": self.draft.version}
        )
        self.assertEqual(status, 200)
        saved = check(
            "/api/agents/save",
            {
                "agent_id": self.draft.agent_id,
                "version": self.draft.version,
                "instructions": "更新审计样例",
                "engine": "report",
                "binding": draft["binding"],
            },
            "draft.save",
        )
        self.assertNotEqual(saved["version"], self.draft.version)
        check(
            "/api/channel-instances/bind-target",
            {
                "instance_id": key["instance_id"],
                "agent_id": self.draft.agent_id,
                "version": saved["version"],
            },
            "bot.bind",
        )
        update = {
            **key,
            "name": "renamed",
            "method": "websocket",
            "credentials": {"app_secret": "synthetic-replacement"},
        }
        result = check("/api/channel-instances/update", update, "channel.credential_replace")
        status, failure = self.request("/api/channel-instances/update", update)
        self.assertEqual(status, 409)
        failed = self.audit_records(str(failure["request_id"]))
        self.assertFalse(
            any(
                row["result"] == "success"
                and row["action"] in ("channel.update", "channel.credential_replace")
                for row in failed
            )
        )
        updated = result["instance"]
        assert isinstance(updated, dict)
        key["revision"] = updated["revision"]
        enabled = check("/api/channel-instances/enable", {**key, "enabled": True}, "channel.enable")
        enabled_instance = enabled["instance"]
        assert isinstance(enabled_instance, dict)
        key["revision"] = enabled_instance["revision"]
        self.tasks.pop(0).run()
        instance_id = key["instance_id"]
        check(
            "/api/channel-mappings/bind",
            {"instance_id": instance_id, "external_id": "ou-private-audit", "account": "tester"},
            "channel.mapping_bind",
        )
        status, mappings = self.request("/api/channel-mappings/list", {"instance_id": instance_id})
        self.assertEqual(status, 200)
        entries = mappings["mappings"]
        assert isinstance(entries, list)
        mapping = entries[0]
        check(
            "/api/channel-mappings/change",
            {"instance_id": instance_id, "mapping_id": mapping["mapping_id"], "account": "user"},
            "channel.mapping_change",
        )
        _, mappings = self.request("/api/channel-mappings/list", {"instance_id": instance_id})
        entries = mappings["mappings"]
        assert isinstance(entries, list)
        mapping = entries[0]
        check(
            "/api/channel-mappings/unbind",
            {"instance_id": instance_id, "mapping_id": mapping["mapping_id"]},
            "channel.mapping_unbind",
        )
        check("/api/channel-instances/enable", {**key, "enabled": False}, "channel.disable")
        records = self.audit_records()
        for marker in (
            "synthetic-app-X",
            "synthetic-replacement",
            "ou-private-audit",
            "env:MODEL_TEST_KEY",
        ):
            self.assertNotIn(marker, str(records))
        self.request("/api/login", {"account": "tester"})
        self.assertEqual(self.request("/api/audit/query", {})[0], 403)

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

        message = AuthenticatedMessage(
            "app-X", "ou-shared", "chat", "event", "msg", "首问 tool_payload_789"
        )

        def bind(key: str, account: str) -> None:
            status, result = self.request(
                "/api/channel-mappings/bind",
                {"instance_id": key, "external_id": message.external_id, "account": account},
            )
            self.assertEqual(status, 200)
            audit = self.audit_records(str(result["request_id"]))
            self.assertTrue(
                any(row["target_id"] == key and row["result"] == "success" for row in audit)
            )

        bind(ids[0], "tester")
        x, y = self.sockets["app-X"], self.sockets["app-Y"]
        other = replace(message, application_id="app-Y")
        y.receive(payload(other))
        self.assertEqual(self.engine.call_count, 0)
        bind(ids[1], "tester")
        x.receive(payload(message))
        (x_session,) = self.app.history.list_sessions(login(self.app, "tester")).sessions
        submitted = [
            row
            for row in self.audit_records()
            if row["action"] == "run.submit"
            and row["result"] == "success"
            and row["session_id"] == x_session.session_id
        ]
        self.assertTrue(submitted)
        self.assertTrue(all(row["request_id"] and row["run_id"] for row in submitted))
        self.assertTrue(all(row["principal_id"] == "tester" for row in submitted))
        related = self.audit_records(str(submitted[0]["request_id"]))
        self.assertTrue(
            any(
                row["action"] == "run.execute" and row["run_id"] == submitted[0]["run_id"]
                for row in related
            )
        )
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
        admin = login(self.app, "admin")
        (y_session,) = [s for s in sessions if s.session_id != x_session.session_id]
        records = self.audit_records()
        for marker in (
            "首问",
            "tool_payload_789",
            "合成回复",
            "我是 tester",
            "ou-shared",
            "token-app-X",
            "token-app-Y",
            "synthetic-app-X",
            "synthetic-app-Y",
        ):
            self.assertNotIn(marker, str(records))
        for session, instance_id in ((x_session, ids[0]), (y_session, ids[1])):
            (turn,) = self.app.history.list_runs(session.session_id, admin)
            related = self.audit_records(turn.run.request_id)
            self.assertEqual(
                [
                    (r["target_id"], r["session_id"], r["run_id"])
                    for r in related
                    if r["action"] == "channel.access" and r["result"] == "success"
                ],
                [(instance_id, session.session_id, turn.run.run_id)],
            )
        before_runs = self.app.history.list_runs(y_session.session_id, admin)
        before_messages = self.app.history.list_messages(y_session.session_id, admin)
        before_audit = {e["audit_id"] for e in self.audit_records()}
        y.receive(payload(replace(other, event_id="revoked")))
        self.assertEqual(self.engine.call_count, 3)
        self.assertEqual(
            self.app.history.list_messages(y_session.session_id, admin), before_messages
        )
        self.assertEqual(self.app.history.list_runs(y_session.session_id, admin), before_runs)
        denials = [
            e
            for e in self.audit_records()
            if e["audit_id"] not in before_audit
            and e["action"] == "channel.access"
            and e["decision"] == "deny"
        ]
        self.assertTrue(denials)
        request_ids = {e["request_id"] for e in denials}
        self.assertEqual(len(request_ids), 1)
        self.assertTrue(all(e["run_id"] is None and e["session_id"] is None for e in denials))
        self.assertNotIn(str(changed["request_id"]), request_ids)
        self.assertTrue(
            any(
                (e["principal_id"], e["target_id"], e["reason_code"])
                == ("tester", ids[1], "permission_denied")
                for e in denials
            )
        )
        x.receive(payload(replace(message, event_id="user-follow")))
        self.assertEqual(self.engine.call_count, 4)
        self.assertEqual(self.sent[-1], "Bearer token-app-X")
        audit = self.audit_records(str(changed["request_id"]))
        self.assertTrue(
            any(row["target_id"] == ids[0] and row["result"] == "success" for row in audit)
        )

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
