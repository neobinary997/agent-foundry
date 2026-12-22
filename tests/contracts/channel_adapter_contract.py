import unittest
from dataclasses import replace
from uuid import uuid4

from agent_foundry.channels import ExternalIdentity, MockIdentitySource, resolve_call_context
from agent_foundry.channels.adapters import (
    AuthenticatedMessage,
    ChannelEvent,
    ChannelRegistry,
    ChannelStatus,
    ChannelTransport,
    ChannelType,
    ChannelUpdate,
)
from agent_foundry.framework.interfaces.channels import ChannelInstance


class ChannelAdapterContract(unittest.TestCase):
    """实现方提供隔离传输并从其认证入口注入单聊样本。"""

    spec: ChannelType

    def create_transport(self) -> ChannelTransport:
        raise NotImplementedError

    def receive(self, message: AuthenticatedMessage, *, app: str = "app") -> None:
        raise NotImplementedError

    def sent(self) -> list[tuple[str, str]]:
        raise NotImplementedError

    def setUp(self) -> None:
        registry = ChannelRegistry()
        registry.register(self.spec, self.create_transport())
        self.assertEqual(registry.types(), (self.spec,))
        self.adapter = registry.resolve(self.spec.channel)
        self.instance = ChannelInstance.create(
            resolve_call_context(MockIdentitySource(), "admin"),
            name="X",
            channel=self.spec.channel,
            application_id="app",
            method=self.spec.methods[0],
            credential_ref=uuid4(),
        )
        self.credentials = {f.name: "synthetic-value" for f in self.spec.fields if f.sensitive}
        self.events: list[ChannelEvent] = []
        self.statuses: list[ChannelUpdate] = []
        self.message = AuthenticatedMessage("app", "sender", "chat", "event", "message", "admin")

    def test_probe_then_start_receive_reply_and_stop(self) -> None:
        self.adapter.test_connection(self.instance, self.credentials)
        self.assertEqual(self.sent(), [])
        connection = self.adapter.start(
            replace(self.instance, enabled=True),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        self.assertEqual(self.statuses[-1].status, ChannelStatus.CONNECTED)
        self.receive(self.message)
        (event,) = self.events
        self.assertEqual(event.identity, ExternalIdentity(self.spec.channel, "app", "sender"))
        self.assertEqual(event.chat.bot_id, self.instance.instance_id)
        self.assertEqual(event.message.text, "admin")
        connection.send_final(event, "result")
        self.assertEqual(self.sent(), [("chat", "result")])
        connection.stop()
        self.assertEqual(self.statuses[-1].status, ChannelStatus.DISABLED)

    def test_disabled_or_mismatched_configuration_cannot_start(self) -> None:
        for instance in (self.instance, replace(self.instance, enabled=True, channel="another")):
            with self.assertRaises(ValueError):
                self.adapter.start(
                    instance, self.credentials, self.events.append, self.statuses.append
                )
        self.assertEqual(self.statuses, [])

    def test_mismatched_or_incomplete_events_and_cross_instance_replies_are_rejected(self) -> None:
        connection = self.adapter.start(
            replace(self.instance, enabled=True),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        self.addCleanup(connection.stop)
        for invalid in (
            replace(self.message, application_id="unknown"),
            replace(self.message, external_id=""),
            replace(self.message, chat_id=""),
            replace(self.message, event_id=""),
            replace(self.message, message_id=""),
        ):
            with self.assertRaises(ValueError):
                self.receive(invalid)
        self.assertEqual(self.events, [])
        self.receive(self.message)
        (event,) = self.events
        for wrong in (
            replace(event, chat=replace(event.chat, bot_id="another")),
            replace(event, chat=replace(event.chat, chat_id="another")),
            replace(event, identity=replace(event.identity, application_id="another")),
        ):
            with self.assertRaises(ValueError):
                connection.send_final(wrong, "result")
        self.assertEqual(self.sent(), [])

    def test_two_instances_keep_independent_callbacks_and_replies(self) -> None:
        second = replace(
            self.instance,
            instance_id=uuid4().hex,
            application_id="other",
            enabled=True,
            credential_ref=uuid4(),
        )
        other_events: list[ChannelEvent] = []
        other_statuses: list[ChannelUpdate] = []
        first = self.adapter.start(
            replace(self.instance, enabled=True),
            self.credentials,
            self.events.append,
            self.statuses.append,
        )
        other = self.adapter.start(
            second, self.credentials, other_events.append, other_statuses.append
        )
        self.addCleanup(other.stop)
        self.receive(self.message)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(other_events, [])
        with self.assertRaises(ValueError):
            other.send_final(self.events[0], "wrong")
        first.stop()
        self.receive(replace(self.message, application_id="other"), app="other")
        self.assertEqual(other_statuses[-1].status, ChannelStatus.CONNECTED)
        self.assertEqual(other_events[0].chat.bot_id, second.instance_id)
        other.send_final(other_events[0], "right")
        self.assertEqual(self.sent(), [("chat", "right")])
