import unittest
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from agent_foundry.channels.adapters import (
    AuthenticatedMessage,
    ChannelFailure,
    ChannelStatus,
    ChannelTransport,
    ChannelType,
    ChannelUpdate,
    ConfigField,
)
from agent_foundry.channels.feishu.adapter import FEISHU
from tests.contracts import channel_adapter_contract

CUSTOM = ChannelType(
    "custom_im",
    ("stream",),
    (
        ConfigField("application_id", "Client ID"),
        ConfigField("access_key", "Access key", sensitive=True),
    ),
)


class ChannelTypeTests(unittest.TestCase):
    def test_form_validates_declared_fields_without_echoing_secrets(self) -> None:
        for spec, method, secret in (
            (FEISHU, "websocket", "app_secret"),
            (CUSTOM, "stream", "access_key"),
        ):
            with self.subTest(channel=spec.channel):
                self.assertEqual([f.name for f in spec.fields if f.sensitive], [secret])
                fields = {"application_id": "app", secret: "synthetic-value"}
                spec.validate(method, fields)
                for invalid in (
                    {"application_id": "app"},
                    {**fields, secret: " "},
                    {**fields, "scope": "spoofed"},
                    {**fields, "application_id": ""},
                ):
                    with self.assertRaises(ValueError) as caught:
                        spec.validate(method, invalid)
                    self.assertNotIn("synthetic-value", str(caught.exception))
                with self.assertRaises(ValueError):
                    spec.validate("unknown", fields)


@dataclass
class LoopbackConnection:
    receiver: Callable[[AuthenticatedMessage], None] | None
    notify: Callable[[ChannelUpdate], None]
    outbox: list[tuple[str, str]]

    def send_final(self, chat_id: str, text: str) -> str:
        if self.receiver is None:
            raise RuntimeError("连接已停止")
        self.outbox.append((chat_id, text))
        return "message-id"

    def stop(self) -> None:
        self.receiver = None
        self.notify(ChannelUpdate(ChannelStatus.DISABLED))


class Loopback:
    def __init__(self) -> None:
        self.connections: dict[str, LoopbackConnection] = {}

    def test_connection(self, method: str, fields: Mapping[str, str]) -> None:
        if fields["application_id"] in self.connections:
            raise RuntimeError("测试不能占用业务连接")

    def start(
        self,
        method: str,
        fields: Mapping[str, str],
        receive: Callable[[AuthenticatedMessage], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> LoopbackConnection:
        connection = LoopbackConnection(receive, notify, [])
        self.connections[fields["application_id"]] = connection
        notify(ChannelUpdate(ChannelStatus.CONNECTED))
        return connection


class FeishuContract(channel_adapter_contract.ChannelAdapterContract):
    spec = FEISHU

    def create_transport(self) -> ChannelTransport:
        self.transport = Loopback()
        return self.transport

    def receive(self, message: AuthenticatedMessage, *, app: str = "app") -> None:
        receiver = self.transport.connections[app].receiver
        assert receiver is not None
        receiver(message)

    def sent(self) -> list[tuple[str, str]]:
        return [item for conn in self.transport.connections.values() for item in conn.outbox]

    def test_transient_disconnect_and_rejected_credentials_have_distinct_safe_reasons(self) -> None:
        connection = self.adapter.start(
            replace(self.instance, enabled=True),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        self.addCleanup(connection.stop)
        notify = self.transport.connections["app"].notify
        for reason in (ChannelFailure.DISCONNECTED, ChannelFailure.AUTHENTICATION):
            notify(ChannelUpdate(ChannelStatus.FAILED, reason))
            self.assertEqual(self.statuses[-1].failure, reason)
        with self.assertRaises(ValueError):
            ChannelUpdate(ChannelStatus.FAILED)


class CustomContract(FeishuContract):
    spec = CUSTOM
