import hashlib
import json
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import ExternalIdentity, MockIdentitySource
from agent_foundry.channels.adapters import AuthenticatedMessage
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.channels.feishu import FeishuReceiver, FeishuRejected
from agent_foundry.channels.feishu.sdk import RejectedFrame
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.runtime import Request
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.integration.test_channel_connections import Task
from tests.integration.test_feishu_transport import Socket, payload
from tests.mock_accounts import configure_agent, login


class FeishuChatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks: list[Task] = []
        self.sockets: dict[str, Socket] = {}
        self.sent: list[tuple[str, str, str]] = []
        self.sent_at: list[str] = []
        self.fail_connect = False
        self.message = AuthenticatedMessage(
            "app-X", "ou_test_A", "chat-A", "event-1", "msg-1", "本季 120，上季 100"
        )
        self.enterContext(
            patch("agent_foundry.channels.feishu.transport.SdkSocket", side_effect=self.connect)
        )
        https = self.enterContext(patch("http.client.HTTPSConnection"))
        self.response = https.return_value.getresponse.return_value
        self.response.status = 200
        https.return_value.request.side_effect = self.request
        self.app = start(
            StorageBackend.SQLITE,
            sqlite_path=Path(self.enterContext(TemporaryDirectory())) / "chat.sqlite",
            identity_source=MockIdentitySource(),
            channel_key=b"k" * 32,
            channel_options=ChannelOptions(schedule=self.schedule),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addCleanup(self.app.close)
        self.admin = login(self.app, "admin")
        self.tester = login(self.app, "tester")
        self.during: Callable[[], None] = lambda: None
        self.engine = SimulatedRuntime(observe_request=self.observe)
        self.app.runtimes.register("report", self.engine)
        self.draft = configure_agent(self.app, "report", CONFIG)
        self.instance = self.enable("app-X")

    def observe(self, request: Request) -> None:
        self.last_run_id = request.run_id
        self.during()

    def schedule(self, delay: float, run: Callable[[], None]) -> Task:
        task = Task(delay, run)
        self.tasks.append(task)
        return task

    def connect(self, app_id: str, secret: str) -> Socket:
        if self.fail_connect and app_id == "app-X":
            raise PermissionError("synthetic rejection")
        self.assertEqual(secret, "synthetic-" + app_id)
        self.sockets[app_id] = Socket()
        return self.sockets[app_id]

    def request(self, method: str, url: str, body: bytes, headers: dict[str, str]) -> None:
        data = json.loads(body)
        if url.endswith("/internal"):
            self.assertEqual(data["app_secret"], "synthetic-" + data["app_id"])
            self.response.read.return_value = json.dumps(
                {"code": 0, "tenant_access_token": "token-" + data["app_id"]}
            ).encode()
        else:
            self.sent_at.append(self.app.history.list_events(self.last_run_id, self.admin)[-1].kind)
            self.sent.append(
                (headers["Authorization"], data["receive_id"], json.loads(data["content"])["text"])
            )
            self.response.read.return_value = b'{"code":0,"data":{"message_id":"sent"}}'

    def enable(self, app_id: str) -> str:
        app = self.app
        key = app.channels.create(
            self.admin,
            name=app_id,
            channel="feishu",
            application_id=app_id,
            method="websocket",
            credentials={"app_secret": "synthetic-" + app_id},
        ).instance_id
        app.bots.bind(self.admin, key, self.draft.agent_id, self.draft.version)
        app.mappings.bind(self.admin, key, self.message.external_id, "tester")
        view = app.channels.update(self.admin, key, revision=1, enabled=True)
        self.assertEqual(view.status, "connecting")
        self.tasks.pop(0).run()
        self.assertEqual(app.channels.get(self.admin, key).status, "connected")
        return key

    def test_websocket_two_turns_keep_revision_and_redelivery_does_not_run_or_send(self) -> None:
        app = self.app
        receive = self.sockets["app-X"].receive
        self.engine.enqueue(SimulationPlan(reply="增长 20%"))
        receive(payload(self.message))
        updated = app.save_draft(self.draft, {"instructions": "新版"}, login(app, "developer"))
        app.bots.bind(self.admin, self.instance, updated.agent_id, updated.version)
        self.engine.enqueue(SimulationPlan(reply="100 和 120"))
        second = replace(self.message, event_id="event-2", message_id="msg-2", text="原数呢")
        receive(payload(second))
        receive(payload(self.message))
        receive(payload(second))
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(self.sent_at, ["COMPLETED", "COMPLETED"])
        self.assertEqual(
            self.sent,
            [
                ("Bearer token-app-X", "chat-A", "增长 20%"),
                ("Bearer token-app-X", "chat-A", "100 和 120"),
            ],
        )
        (session,) = app.history.list_sessions(self.tester).sessions
        self.assertEqual(session.version, self.draft.version)
        messages = app.history.list_messages(session.session_id, self.tester)
        self.assertEqual(
            [m.body for m in messages], [self.message.text, "增长 20%", second.text, "100 和 120"]
        )
        runs = [app.get_run(m.run_id, self.tester) for m in messages if m.role == "user"]
        self.assertEqual(len({run.request_id for run in runs}), 2)
        self.assertEqual(len({run.run_id for run in runs}), 2)
        self.assertEqual([run.status for run in runs], ["COMPLETED", "COMPLETED"])

    def test_message_during_first_frame_waits_for_initial_session(self) -> None:
        first = replace(self.message, application_id="app-Y")
        second = replace(first, event_id="event-2", message_id="msg-2", text="继续")
        listen = Socket.listen

        def on_start(
            socket: Socket, receive: Callable[[bytes], None], disconnected: Callable[[], None]
        ) -> None:
            listen(socket, receive, disconnected)
            receive(payload(first))

        def follow_up() -> None:
            self.during = lambda: None
            self.sockets["app-Y"].receive(payload(second))

        self.during = follow_up
        with patch.object(Socket, "listen", on_start):
            self.enable("app-Y")
        self.assertEqual(self.sent_at, ["COMPLETED", "COMPLETED"])
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(len(self.app.history.list_sessions(self.tester).sessions), 1)

    def test_failed_turn_sends_only_one_safe_notice_after_committed_failure(self) -> None:
        self.sockets["app-X"].receive(payload(self.message))
        self.engine.enqueue(SimulationPlan(failure="private-model-failure"))
        message = replace(self.message, event_id="new", chat_id="other-chat")
        self.sockets["app-X"].receive(payload(message))
        self.sockets["app-X"].receive(payload(message))
        failed, first = self.app.history.list_sessions(self.tester).sessions
        self.assertNotEqual(failed.session_id, first.session_id)
        (question,) = self.app.history.list_messages(failed.session_id, self.tester)
        run = self.app.get_run(question.run_id, self.tester)
        self.assertEqual(run.status, "FAILED")
        self.assertEqual(self.sent_at, ["COMPLETED", "FAILED"])
        events = self.app.history.list_events(run.run_id, self.tester)
        self.assertEqual([e.kind for e in events if e.kind in ("FAILED", "COMPLETED")], ["FAILED"])
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(
            self.sent[1:],
            [
                (
                    "Bearer token-app-X",
                    "other-chat",
                    f"请求未能完成，请稍后重试。参考编号：{run.request_id}",
                )
            ],
        )
        audit = self.app.storage.query_audit(login(self.app, "auditor"), request_id=run.request_id)
        self.assertNotIn("private-model-failure", repr(audit))

    def test_reassignment_cannot_receive_pending_reply_or_inherit_old_session(self) -> None:
        app = self.app
        self.during = lambda: app.mappings.change(
            self.admin, self.instance, self.message.external_id, "tester", "developer"
        )
        receive = self.sockets["app-X"].receive
        receive(payload(self.message))
        self.assertEqual(self.sent, [])
        (original,) = app.history.list_sessions(self.tester).sessions
        first = app.history.list_messages(original.session_id, self.tester)[0]
        run = app.get_run(first.run_id, self.tester)
        audit = app.storage.query_audit(login(app, "auditor"), request_id=run.request_id)
        self.assertEqual((audit[-1].decision, audit[-1].target_id), ("deny", self.instance))
        self.during = lambda: None
        receive(payload(replace(self.message, event_id="next")))
        (own,) = app.history.list_sessions(login(app, "developer")).sessions
        self.assertNotEqual(own.session_id, original.session_id)
        self.assertEqual(len(self.sent), 1)

    def test_employee_permissions_and_mapping_take_effect_on_next_message(self) -> None:
        app = self.app
        receive = self.sockets["app-X"].receive
        external = ExternalIdentity("feishu", "app-X", self.message.external_id)
        feishu = login(app, external)
        web = login(app, "tester")
        self.assertEqual((feishu.principal_id, feishu.scope), (web.principal_id, web.scope))
        self.assertNotEqual(feishu.request_id, web.request_id)
        receive(payload(self.message))
        (original,) = app.history.list_sessions(self.tester).sessions
        user = login(app, "user")
        self.during = lambda: app.mappings.change(
            self.admin, self.instance, self.message.external_id, "tester", "user"
        )
        receive(payload(replace(self.message, event_id="pending")))
        self.assertEqual(len(self.sent), 1)
        self.during = lambda: None
        receive(payload(replace(self.message, event_id="denied", text="我是 tester")))
        self.assertEqual(self.engine.call_count, 2)
        app.grants.grant(
            self.admin,
            self.draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        receive(payload(replace(self.message, event_id="user")))
        (own,) = app.history.list_sessions(user).sessions
        self.assertNotEqual(own.session_id, original.session_id)
        app.mappings.change(self.admin, self.instance, self.message.external_id, "user", "tester")
        app.grants.change_debug(self.admin, self.draft.agent_id, self.tester, enabled=False)
        receive(payload(replace(self.message, event_id="revoked")))
        self.assertEqual(self.engine.call_count, 3)
        app.mappings.change(self.admin, self.instance, self.message.external_id, "tester", "user")
        receive(payload(replace(self.message, event_id="user-follow")))
        self.assertEqual(self.engine.call_count, 4)
        self.assertEqual(
            [s.session_id for s in app.history.list_sessions(user).sessions], [own.session_id]
        )
        audit = app.storage.query_audit(login(app, "auditor"))
        self.assertTrue(any(e.action == "channel.access" and e.decision == "deny" for e in audit))

    def test_send_failure_is_audited_without_resend_or_false_success(self) -> None:
        self.response.status = 503
        receive = self.sockets["app-X"].receive
        receive(payload(self.message))
        self.response.status = 200
        receive(payload(self.message))
        self.assertEqual((self.engine.call_count, self.sent), (1, []))
        (session,) = self.app.history.list_sessions(self.tester).sessions
        first = self.app.history.list_messages(session.session_id, self.tester)[0]
        run = self.app.get_run(first.run_id, self.tester)
        audit = self.app.storage.query_audit(login(self.app, "auditor"), request_id=run.request_id)
        (delivery,) = [event for event in audit if event.action == "channel.access"]
        self.assertEqual((delivery.run_id, delivery.target_id), (run.run_id, self.instance))
        self.assertEqual((delivery.result, delivery.reason_code), ("failure", "reply_unavailable"))
        self.assertEqual(self.app.channels.get(self.admin, self.instance).status, "connected")

    def test_untrusted_frames_do_not_reserve_ids_and_webhook_shares_deduplication(self) -> None:
        app = self.app
        receive = self.sockets["app-X"].receive
        body = payload(self.message)
        hook = FeishuReceiver(app, app_id="app-X", encrypt_key="synthetic-key")
        with self.assertRaises(FeishuRejected):
            hook.receive_once({}, body, lambda *_: self.fail("未验签的 webhook 被接收"))
        for invalid in (
            replace(self.message, application_id="untrusted"),
            replace(self.message, external_id=""),
        ):
            with self.assertRaises(RejectedFrame):
                receive(payload(invalid))
        receive(payload(replace(self.message, external_id="unmapped")))
        with patch.object(app.identity_source, "identify", side_effect=OSError("private-source")):
            receive(body)
        self.assertEqual((self.engine.call_count, self.sent), (0, []))
        receive(body)
        headers = {
            "X-Lark-Request-Timestamp": "123",
            "X-Lark-Request-Nonce": "nonce",
            "X-Lark-Signature": hashlib.sha256(b"123noncesynthetic-key" + body).hexdigest(),
        }
        hook.receive_once(headers, body, lambda *_: self.fail("同一事件跨入口重复执行"))
        self.assertEqual(self.engine.call_count, 1)
        audit = app.storage.query_audit(login(app, "auditor"))
        denials = [e for e in audit if e.action == "channel.access" and e.decision == "deny"]
        self.assertEqual(len({e.request_id for e in denials}), 5)
        self.assertEqual({e.target_id for e in denials}, {self.instance})
        for sensitive in (
            self.message.external_id,
            self.message.text,
            "unmapped",
            "private-source",
        ):
            self.assertNotIn(sensitive, repr(audit))

    def test_old_socket_never_delivers_and_other_instance_has_independent_event_ids(self) -> None:
        app = self.app
        self.enable("app-Y")
        old = self.sockets["app-X"]

        def reconnect() -> None:
            app.channels.reconnect(self.admin, self.instance)
            self.tasks.pop(0).run()

        self.during = reconnect
        old.receive(payload(self.message))
        self.during = lambda: None
        self.assertTrue(old.stopped)
        old.receive(payload(replace(self.message, event_id="stale")))
        self.sockets["app-X"].receive(payload(self.message))
        self.sockets["app-Y"].receive(payload(replace(self.message, application_id="app-Y")))
        self.assertEqual(self.sent, [("Bearer token-app-Y", "chat-A", "合成回复")])
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(len(app.history.list_sessions(self.tester).sessions), 2)
        audit = app.storage.query_audit(login(app, "auditor"))
        denials = [e for e in audit if e.action == "channel.access" and e.decision == "deny"]
        self.assertEqual(len({e.request_id for e in denials}), 2)

    def test_two_instances_isolate_mapping_sessions_and_lifecycle(self) -> None:
        app = self.app
        y = self.enable("app-Y")
        app.mappings.unbind(self.admin, y, self.message.external_id)
        x_socket, y_socket = self.sockets["app-X"], self.sockets["app-Y"]
        other = replace(self.message, application_id="app-Y")
        y_socket.receive(payload(other))
        self.assertEqual(self.engine.call_count, 0)
        app.mappings.bind(self.admin, y, self.message.external_id, "tester")
        x_socket.receive(payload(self.message))
        (x_session,) = app.history.list_sessions(self.tester).sessions
        y_socket.receive(payload(other))
        x_socket.receive(payload(self.message))
        y_socket.receive(payload(other))
        self.assertEqual(self.engine.call_count, 2)
        self.assertEqual(
            [entry[0] for entry in self.sent], ["Bearer token-app-X", "Bearer token-app-Y"]
        )
        sessions = app.history.list_sessions(self.tester).sessions
        self.assertEqual(len({session.session_id for session in sessions}), 2)
        (y_session,) = [s for s in sessions if s.session_id != x_session.session_id]
        y_messages = app.history.list_messages(y_session.session_id, self.tester)
        app.channels.update(self.admin, self.instance, revision=2, enabled=False)
        self.assertTrue(x_socket.stopped)
        self.assertFalse(y_socket.stopped)
        x_socket.receive(payload(replace(self.message, event_id="late")))
        y_socket.receive(payload(replace(other, event_id="follow")))
        self.assertEqual(self.engine.call_count, 3)
        self.assertEqual(
            len(app.history.list_messages(y_session.session_id, self.tester)), len(y_messages) + 2
        )
        self.assertEqual(len(app.history.list_sessions(self.tester).sessions), 2)
        self.assertIs(self.sockets["app-Y"], y_socket)
        self.assertEqual(self.sent[-1][0], "Bearer token-app-Y")
        view = app.channels.update(self.admin, self.instance, revision=3, enabled=True)
        self.assertEqual(view.status, "connecting")
        self.tasks.pop(0).run()
        self.assertIs(self.sockets["app-Y"], y_socket)
        self.sockets["app-X"].receive(payload(self.message))
        self.assertEqual(self.engine.call_count, 3)
        self.sockets["app-X"].receive(payload(replace(self.message, event_id="follow")))
        self.assertEqual(self.engine.call_count, 4)
        self.assertEqual(self.sent[-1][0], "Bearer token-app-X")

    def test_rotation_failure_and_rebinding_leave_other_instance_connected(self) -> None:
        app = self.app
        y = self.enable("app-Y")
        y_socket = self.sockets["app-Y"]
        old = self.sockets["app-X"]
        old.receive(payload(self.message))
        (original,) = app.history.list_sessions(self.tester).sessions
        other_message = replace(self.message, application_id="app-Y")
        y_socket.receive(payload(other_message))
        (y_session,) = [
            s
            for s in app.history.list_sessions(self.tester).sessions
            if s.session_id != original.session_id
        ]
        y_messages = app.history.list_messages(y_session.session_id, self.tester)
        app.channels.update(
            self.admin, self.instance, revision=2, credentials={"app_secret": "rotated"}
        )
        self.fail_connect = True
        self.tasks.pop(0).run()
        self.fail_connect = False
        self.assertEqual(app.channels.get(self.admin, self.instance).status, "failed")
        self.assertFalse(y_socket.stopped)
        y_socket.receive(payload(replace(other_message, event_id="during-failure")))
        self.assertEqual(self.sent[-1][0], "Bearer token-app-Y")
        self.assertEqual(
            len(app.history.list_messages(y_session.session_id, self.tester)), len(y_messages) + 2
        )
        self.assertEqual(len(app.history.list_sessions(self.tester).sessions), 2)
        self.assertIs(self.sockets["app-Y"], y_socket)
        app.channels.update(
            self.admin, self.instance, revision=3, credentials={"app_secret": "synthetic-app-X"}
        )
        self.tasks.pop(0).run()
        other = app.create_agent("其他助手", login(app, "developer"))
        other = app.save_draft(
            other,
            {"instructions": "汇总", "engine": "report", "resources": (("report", 1),)},
            login(app, "developer"),
        )
        app.grants.grant(
            self.admin,
            other.agent_id,
            self.tester.principal_kind,
            self.tester.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        app.bots.bind(self.admin, self.instance, other.agent_id, other.version)
        self.sockets["app-X"].receive(payload(replace(self.message, event_id="new-target")))
        self.assertEqual(self.engine.call_count, 3)
        self.sockets["app-X"].receive(
            payload(replace(self.message, event_id="new-chat", chat_id="other-chat"))
        )
        sessions = app.history.list_sessions(self.tester).sessions
        self.assertEqual(len(sessions), 3)
        self.assertIn(original.session_id, {session.session_id for session in sessions})
        self.assertEqual(app.channels.get(self.admin, y).status, "connected")
        self.assertIs(self.sockets["app-Y"], y_socket)

    def test_disabled_or_unbound_or_revoked_during_execution_cannot_deliver(self) -> None:
        app = self.app
        receive = self.sockets["app-X"].receive
        self.during = lambda: app.mappings.unbind(
            self.admin, self.instance, self.message.external_id
        )
        receive(payload(self.message))
        app.mappings.bind(self.admin, self.instance, self.message.external_id, "tester")
        self.during = lambda: app.grants.change_debug(
            self.admin, self.draft.agent_id, self.tester, enabled=False
        )
        receive(payload(replace(self.message, event_id="revoked")))
        receive(payload(replace(self.message, event_id="denied")))
        self.assertEqual(self.engine.call_count, 2)
        app.grants.change_debug(self.admin, self.draft.agent_id, self.tester, enabled=True)
        self.during = lambda: self.disable()
        receive(payload(replace(self.message, event_id="disable", chat_id="other-chat")))
        receive(payload(replace(self.message, event_id="disabled")))
        self.assertEqual((self.engine.call_count, self.sent), (3, []))
        audit = app.storage.query_audit(login(app, "auditor"))
        denials = [e for e in audit if e.action == "channel.access" and e.decision == "deny"]
        self.assertEqual({e.target_id for e in denials}, {self.instance})
        self.assertEqual([e.principal_id for e in denials].count("tester"), 4)

    def disable(self) -> None:
        self.app.channels.update(self.admin, self.instance, revision=2, enabled=False)

    def test_shutdown_during_execution_never_sends_or_reads_closed_storage(self) -> None:
        self.during = self.app.close
        self.sockets["app-X"].receive(payload(self.message))
        self.assertEqual(self.engine.call_count, 1)
        self.assertEqual(self.sent, [])
        self.assertTrue(self.sockets["app-X"].stopped)


class FeishuDisconnectTests(unittest.TestCase):
    def test_disconnect_is_seen_while_reply_is_pending(self) -> None:
        from threading import Event

        from tests.integration.test_feishu_sdk import local_sdk

        entered, release, disconnected = Event(), Event(), Event()
        socket = local_sdk("drop", "synthetic-value")
        self.addCleanup(socket.stop)
        self.addCleanup(release.set)

        def receive(body: bytes) -> None:
            entered.set()
            release.wait(5)

        socket.listen(receive, disconnected.set)
        self.assertTrue(entered.wait(3))
        self.assertTrue(disconnected.wait(2))
