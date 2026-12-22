import json
import unittest
from collections.abc import Callable
from dataclasses import replace
from unittest.mock import Mock, patch

from agent_foundry.channels.adapters import (
    AuthenticatedMessage,
    ChannelFailure,
    ChannelStatus,
    ChannelTransport,
    ChannelUpdate,
)
from agent_foundry.channels.feishu import FeishuSendError, FeishuTransport
from agent_foundry.channels.feishu.adapter import FEISHU
from tests.contracts import channel_adapter_contract

FIELDS = {"application_id": "app", "app_secret": "synthetic-value"}


class FeishuProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.probe = self.enterContext(patch("agent_foundry.channels.feishu.sdk.probe_endpoint"))

    def test_probe_distinguishes_service_outage_from_rejected_credentials(self) -> None:
        deny = Mock()
        transport = FeishuTransport(record_denial=deny)
        with patch("http.client.HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value
            response.status = 503
            response.read.return_value = b'{"code":500}'
            with self.assertRaises(ConnectionError):
                transport.test_connection("websocket", FIELDS)
            response.status = 200
            response.read.return_value = b'{"code":0,"tenant_access_token":"synthetic-token"}'
            self.probe.side_effect = ConnectionError("private-url")
            with self.assertRaisesRegex(ConnectionError, "^feishu_connection_failed$"):
                transport.test_connection("websocket", FIELDS)
        deny.assert_not_called()

    def test_probe_authenticates_without_subscribing_or_sending(self) -> None:
        with patch("http.client.HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"code":0,"tenant_access_token":"synthetic-token"}'
            FeishuTransport(record_denial=Mock()).test_connection("websocket", FIELDS)
            self.probe.assert_called_once_with("app", "synthetic-value")
            https.return_value.request.assert_called_once()
            method, url, body, _ = https.return_value.request.call_args.args
            self.assertEqual(method, "POST")
            self.assertEqual(url, "/open-apis/auth/v3/tenant_access_token/internal")
            self.assertEqual(json.loads(body), {"app_id": "app", "app_secret": "synthetic-value"})
            https.return_value.close.assert_called_once()

    def test_probe_errors_are_safe_and_classified(self) -> None:
        deny = Mock()
        transport = FeishuTransport(record_denial=deny)
        with patch("http.client.HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"code":10003,"msg":"synthetic-value"}'
            with self.assertRaisesRegex(PermissionError, "^feishu_authentication_failed$"):
                transport.test_connection("websocket", FIELDS)
            deny.assert_called_once()
            self.assertEqual(deny.call_args.args[2], "unauthenticated")
            https.return_value.request.side_effect = OSError("synthetic-value")
            with self.assertRaisesRegex(ConnectionError, "^feishu_connection_failed$") as caught:
                transport.test_connection("websocket", FIELDS)
            self.assertIsNone(caught.exception.__context__)


def payload(message: AuthenticatedMessage) -> bytes:
    return json.dumps(
        {
            "schema": "2.0",
            "header": {
                "app_id": message.application_id,
                "event_id": message.event_id,
                "event_type": "im.message.receive_v1",
            },
            "event": {
                "sender": {"sender_id": {"open_id": message.external_id}, "sender_type": "user"},
                "message": {
                    "message_id": message.message_id,
                    "chat_id": message.chat_id,
                    "chat_type": "p2p",
                    "message_type": "text",
                    "content": json.dumps({"text": message.text}),
                },
            },
        }
    ).encode()


class Socket:
    stopped = False

    def listen(self, receive: Callable[[bytes], None], disconnected: Callable[[], None]) -> None:
        self.receive = receive
        self.disconnected = disconnected

    def stop(self) -> None:
        self.stopped = True


class FeishuContract(channel_adapter_contract.ChannelAdapterContract):
    spec = FEISHU

    def create_transport(self) -> ChannelTransport:
        self.enterContext(patch("agent_foundry.channels.feishu.sdk.probe_endpoint"))
        self.sockets: dict[str, Socket] = {}
        self.outbox: list[tuple[str, str]] = []
        self.deny = Mock()
        self.https = self.enterContext(patch("http.client.HTTPSConnection"))
        connection = self.https.return_value
        response = connection.getresponse.return_value
        response.status = 200

        def request(method: str, url: str, body: bytes, headers: dict[str, str]) -> None:
            data = json.loads(body)
            if url.endswith("/internal"):
                response.read.return_value = json.dumps(
                    {"code": 0, "tenant_access_token": "token-" + data["app_id"]}
                ).encode()
            else:
                self.outbox.append((data["receive_id"], json.loads(data["content"])["text"]))
                response.read.return_value = b'{"code":0,"data":{"message_id":"sent"}}'

        connection.request.side_effect = request

        def connect(app: str, secret: str) -> Socket:
            self.assertEqual(secret, "synthetic-value")
            socket = Socket()
            self.sockets[app] = socket
            return socket

        return FeishuTransport(record_denial=self.deny, connect=connect)

    def receive(self, message: AuthenticatedMessage, *, app: str = "app") -> None:
        self.sockets[app].receive(payload(message))

    def sent(self) -> list[tuple[str, str]]:
        return self.outbox

    def test_disconnect_disables_old_callbacks_and_does_not_share_tokens(self) -> None:
        first = self.adapter.start(
            replace(self.instance, enabled=True),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        other = self.adapter.start(
            replace(self.instance, enabled=True, application_id="second", instance_id="second"),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        self.addCleanup(other.stop)
        for app, connection in (("app", first), ("second", other)):
            self.receive(replace(self.message, application_id=app), app=app)
            connection.send_final(self.events[-1], "reply")
            self.assertEqual(
                self.https.return_value.request.call_args.args[3]["Authorization"],
                "Bearer token-" + app,
            )
        self.sockets["app"].disconnected()
        self.assertEqual(
            self.statuses[-1], ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED)
        )
        self.assertTrue(self.sockets["app"].stopped)
        self.assertFalse(self.sockets["second"].stopped)
        with self.assertRaises(FeishuSendError):
            first.send_final(self.events[0], "after disconnect")
        other.stop()
        self.receive(self.message)
        self.receive(replace(self.message, application_id="second"), app="second")
        self.assertEqual(len(self.events), 2)

    def test_wrong_sender_event_target_and_malformed_payload_have_only_safe_denials(self) -> None:
        connection = self.adapter.start(
            replace(self.instance, enabled=True),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        self.addCleanup(connection.stop)
        original = payload(self.message)
        for before, after in (
            (b'"app"', b'"other"'),
            (b'"user"', b'"app"'),
            (b'"sender"', b'""'),
            (b"im.message.receive_v1", b"ignored"),
            (b'"p2p"', b'"group"'),
            (b'"text"', b'"image"'),
            (original, b"{private-body"),
        ):
            with self.subTest(field=before):
                self.deny.reset_mock()
                with self.assertRaisesRegex(ValueError, "^feishu_event_rejected$") as failure:
                    self.sockets["app"].receive(original.replace(before, after))
                self.assertIsNone(failure.exception.__context__)
                self.deny.assert_called_once()
                channel, request, reason, application_id = self.deny.call_args.args
                self.assertEqual(application_id, "app")
                self.assertEqual((channel, reason), ("feishu", "unauthenticated"))
                self.assertRegex(request, r"^[0-9a-f]{32}$")
        self.assertFalse(self.events)

    def test_listener_setup_failure_closes_the_authenticated_socket(self) -> None:
        socket = Socket()
        transport = FeishuTransport(record_denial=self.deny, connect=lambda app, secret: socket)
        with (
            patch.object(socket, "listen", side_effect=RuntimeError("private-body")),
            self.assertRaisesRegex(ConnectionError, "^feishu_connection_failed$") as caught,
        ):
            transport.start("websocket", FIELDS, Mock(), self.statuses.append)
        self.assertIsNone(caught.exception.__context__)
        self.assertTrue(socket.stopped)
        self.assertEqual(
            self.statuses[-1], ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED)
        )
