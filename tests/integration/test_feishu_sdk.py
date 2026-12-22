import asyncio
import json
import multiprocessing
import unittest
from importlib import import_module
from multiprocessing.connection import Connection
from threading import Event
from unittest.mock import Mock, patch

from agent_foundry.channels.adapters import (
    AuthenticatedMessage,
    ChannelFailure,
    ChannelStatus,
    ChannelUpdate,
)
from agent_foundry.channels.feishu import FeishuTransport
from agent_foundry.channels.feishu.sdk import SdkSocket, probe_endpoint, run_sdk
from tests.integration.test_feishu_transport import payload


class LocalWebsocket:
    def __init__(self, app: str) -> None:
        self.app = app
        self.closed = asyncio.Event()
        self.delivered = False

    async def recv(self) -> bytes:
        if self.delivered:
            await self.closed.wait()
            raise OSError("synthetic-value")
        self.delivered = True
        sdk = import_module("lark_oapi.ws.client")
        frame = sdk.Frame()
        frame.method = sdk.FrameType.DATA.value
        frame.SeqID = 1
        frame.LogID = 1
        frame.service = 1
        for name, value in (
            ("message_id", "msg"),
            ("trace_id", "trace"),
            ("sum", "1"),
            ("seq", "0"),
            ("type", "event"),
        ):
            header = frame.headers.add()
            header.key, header.value = name, value
        frame.payload = payload(
            AuthenticatedMessage(self.app, "sender", "chat", "event", "msg", "hello")
        )
        return bytes(frame.SerializeToString())

    async def send(self, data: bytes) -> None:
        if self.app == "drop" and self.delivered:
            self.closed.set()

    async def wait_closed(self) -> None:
        await self.closed.wait()

    async def close(self) -> None:
        self.closed.set()


def offline(app: str, secret: str, pipe: Connection, probe: bool) -> None:
    async def connect(url: str, **kwargs: object) -> LocalWebsocket:
        if probe:
            raise AssertionError("probe opened a websocket")
        return LocalWebsocket(app)

    with patch("requests.post") as request, patch("websockets.connect", connect):
        response = Mock()
        response.status_code = 200
        response.content = json.dumps(
            {"code": 0, "data": {"URL": "wss://example.invalid/?device_id=x&service_id=1"}}
        ).encode()
        if app == "bad":
            response.content = b'{"code":10003,"msg":"synthetic-value"}'

        def authenticate(url: str, *, headers: object, json: dict[str, str]) -> Mock:
            if json != {"AppID": app, "AppSecret": secret}:
                raise AssertionError("unexpected application credentials")
            if not url.endswith("/callback/ws/endpoint"):
                raise AssertionError("unexpected endpoint")
            if app == "offline":
                raise OSError("synthetic-value")
            return response

        request.side_effect = authenticate
        run_sdk(app, secret, pipe, probe)


def local_sdk(app: str, secret: str) -> SdkSocket:
    return SdkSocket(app, secret, worker=offline)


class SdkTests(unittest.TestCase):
    def test_sdk_receives_frames_and_releases_only_its_own_worker(self) -> None:
        before = set(multiprocessing.active_children())
        transport = FeishuTransport(record_denial=Mock(), connect=local_sdk)
        events: list[AuthenticatedMessage] = []
        statuses: list[ChannelUpdate] = []
        received = Event()

        def receive(event: AuthenticatedMessage) -> None:
            events.append(event)
            received.set()

        connections = []
        for app in ("x", "y"):
            received.clear()
            connection = transport.start(
                "websocket",
                {"application_id": app, "app_secret": "synthetic-value"},
                receive,
                statuses.append,
            )
            self.addCleanup(connection.stop)
            connections.append(connection)
            self.assertTrue(received.wait(5))
            self.assertEqual(
                events[-1], AuthenticatedMessage(app, "sender", "chat", "event", "msg", "hello")
            )
            self.assertEqual(statuses[-1].status, ChannelStatus.CONNECTED)
        connections[0].stop()
        self.assertEqual(len(set(multiprocessing.active_children()) - before), 1)
        connections[1].stop()
        self.assertFalse(set(multiprocessing.active_children()) - before)

    def test_failed_authentication_is_audited_and_never_dispatches(self) -> None:
        before = set(multiprocessing.active_children())
        deny = Mock()
        transport = FeishuTransport(record_denial=deny, connect=local_sdk)
        statuses: list[ChannelUpdate] = []
        events: list[AuthenticatedMessage] = []
        with self.assertRaisesRegex(PermissionError, "^feishu_authentication_failed$") as caught:
            transport.start(
                "websocket",
                {"application_id": "bad", "app_secret": "synthetic-value"},
                events.append,
                statuses.append,
            )
        self.assertIsNone(caught.exception.__context__)
        self.assertEqual(
            statuses,
            [
                ChannelUpdate(ChannelStatus.CONNECTING),
                ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.AUTHENTICATION),
            ],
        )
        self.assertEqual(events, [])
        deny.assert_called_once()
        self.assertEqual(deny.call_args.args[2], "unauthenticated")
        self.assertFalse(set(multiprocessing.active_children()) - before)

    def test_receiver_failure_is_reported_without_leaking_exception_or_leaving_a_worker(
        self,
    ) -> None:
        failed = Event()
        before = set(multiprocessing.active_children())

        def notify(update: ChannelUpdate) -> None:
            if update == ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED):
                failed.set()

        def fail(message: AuthenticatedMessage) -> None:
            raise RuntimeError("sensitive-message")

        with patch("threading.excepthook") as unhandled:
            connection = FeishuTransport(record_denial=Mock(), connect=local_sdk).start(
                "websocket",
                {"application_id": "drop", "app_secret": "synthetic-value"},
                fail,
                notify,
            )
            self.addCleanup(connection.stop)
            self.assertTrue(failed.wait(3))
            unhandled.assert_not_called()
        self.assertFalse(set(multiprocessing.active_children()) - before)

    def test_endpoint_probe_checks_sdk_auth_without_opening_a_websocket(self) -> None:
        before = set(multiprocessing.active_children())
        probe_endpoint("app", "synthetic-value", worker=offline)
        for app, kind, reason in (
            ("bad", PermissionError, "feishu_authentication_failed"),
            ("offline", ConnectionError, "feishu_connection_failed"),
        ):
            with self.subTest(app=app), self.assertRaisesRegex(kind, "^" + reason + "$") as caught:
                probe_endpoint(app, "synthetic-value", worker=offline)
            self.assertIsNone(caught.exception.__context__)
        self.assertFalse(set(multiprocessing.active_children()) - before)
