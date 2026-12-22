import unittest
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.channels.adapters import (
    AuthenticatedMessage,
    ChannelEvent,
    ChannelFailure,
    ChannelRegistry,
    ChannelStatus,
    ChannelUpdate,
)
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.channels.feishu.adapter import FEISHU
from agent_foundry.framework.interfaces.storage import Transaction
from tests.contracts.test_channel_adapters import Loopback, LoopbackConnection
from tests.mock_accounts import login


@dataclass
class Task:
    delay: float
    run: Callable[[], None]
    cancelled: bool = False

    def cancel(self) -> None:
        self.cancelled = True


class Transport(Loopback):
    def __init__(self) -> None:
        super().__init__()
        self.block: dict[str, tuple[Event, Event]] = {}
        self.failures: dict[str, ChannelFailure] = {}
        self.starts: list[tuple[str, str]] = []

    def test_connection(self, method: str, fields: Mapping[str, str]) -> None:
        if self.failures.get(fields["application_id"]) == ChannelFailure.AUTHENTICATION:
            raise PermissionError(fields["app_secret"])

    def start(
        self,
        method: str,
        fields: Mapping[str, str],
        receive: Callable[[AuthenticatedMessage], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> LoopbackConnection:
        app = fields["application_id"]
        self.starts.append((app, fields["app_secret"]))
        if app in self.block:
            started, resume = self.block[app]
            started.set()
            if not resume.wait(5):
                raise TimeoutError
        if failure := self.failures.get(app):
            notify(ChannelUpdate(ChannelStatus.FAILED, failure))
            if failure == ChannelFailure.AUTHENTICATION:
                raise PermissionError(fields["app_secret"])
            raise ConnectionError(fields["app_secret"])
        return super().start(method, fields, receive, notify)


class ChannelConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = Transport()
        self.events: list[ChannelEvent] = []
        self.tasks: list[Task] = []
        self.path = Path(self.enterContext(TemporaryDirectory())) / "channels.sqlite"
        self.app = self.open_app()

    def schedule(self, delay: float, run: Callable[[], None]) -> Task:
        task = Task(delay, run)
        self.tasks.append(task)
        return task

    def advance(self, delay: float = 0) -> None:
        task = self.tasks.pop(0)
        self.assertEqual(task.delay, delay)
        self.assertFalse(task.cancelled)
        task.run()

    def open_app(
        self, key: bytes | None = b"k" * 32, *, receive: bool = True
    ) -> Application[object]:
        adapters = ChannelRegistry()
        adapters.register(FEISHU, self.transport)
        app = start(
            StorageBackend.SQLITE,
            sqlite_path=self.path,
            identity_source=MockIdentitySource(),
            channel_key=key,
            channel_options=ChannelOptions(
                adapters, self.schedule, self.events.append if receive else None
            ),
        )
        self.addCleanup(app.close)
        return app

    def create(self, name: str, *, enable: bool = True) -> str:
        admin = login(self.app, "admin")
        item = self.app.channels.create(
            admin,
            name=name,
            channel="feishu",
            application_id=name,
            method="websocket",
            credentials={"app_secret": "synthetic"},
        )
        self.assertEqual(item.status, "disabled")
        if enable:
            draft = self.app.create_agent(name, login(self.app, "developer"))
            self.app.bots.bind(admin, item.instance_id, draft.agent_id, draft.version)
            view = self.app.channels.update(admin, item.instance_id, revision=1, enabled=True)
            self.assertTrue(view.enabled)
            self.assertEqual(view.status, "connecting")
            self.advance()
        return item.instance_id

    def test_one_receiver_per_instance_and_only_committed_rotation_restarts_it(self) -> None:
        x, y = self.create("X"), self.create("Y")
        admin = login(self.app, "admin")
        self.assertEqual([i.status for i in self.app.channels.list(admin)], ["connected"] * 2)
        old = self.transport.connections["X"]
        receive = old.receiver
        assert receive is not None
        message = AuthenticatedMessage("X", "employee", "chat", "event", "id", "text")
        receive(message)
        self.assertEqual(len(self.events), 1)
        draft = self.app.create_agent("other", login(self.app, "developer"))
        self.app.bots.bind(admin, x, draft.agent_id, draft.version)
        self.app.mappings.bind(admin, x, "employee", "user")
        self.app.channels.update(admin, x, revision=2, credentials={"app_secret": ""})
        with self.assertRaises(ValueError):
            self.app.channels.update(admin, x, revision=2, credentials={"app_secret": "outdated"})
        self.assertEqual(self.tasks, [])
        self.assertIsNotNone(old.receiver)
        self.app.channels.update(admin, x, revision=3, credentials={"app_secret": "new"})
        self.assertIsNone(old.receiver)
        self.advance()
        receive(message)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(
            self.transport.starts, [("X", "synthetic"), ("Y", "synthetic"), ("X", "new")]
        )
        self.assertEqual(self.app.channels.get(admin, y).status, "connected")
        self.app.channels.update(admin, x, revision=4, enabled=False)
        self.assertIsNone(self.transport.connections["X"].receiver)
        self.assertIsNotNone(self.transport.connections["Y"].receiver)
        self.app.close()
        self.assertIsNone(self.transport.connections["Y"].receiver)

    def test_transient_failures_back_off_until_disabled_or_authentication_fails(self) -> None:
        x = self.create("X")
        admin = login(self.app, "admin")
        notify = self.transport.connections["X"].notify
        notify(ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED))
        self.assertEqual(self.app.channels.get(admin, x).status, "reconnecting")
        self.transport.failures["X"] = ChannelFailure.DISCONNECTED
        self.advance(1)
        self.transport.failures["X"] = ChannelFailure.AUTHENTICATION
        self.advance(2)
        notify(ChannelUpdate(ChannelStatus.CONNECTED))
        failed = self.app.channels.get(admin, x)
        self.assertEqual(
            (failed.enabled, failed.status, failed.failure), (True, "failed", "authentication")
        )
        self.assertNotIn("synthetic", repr(failed))
        self.assertEqual(self.tasks, [])
        with self.assertRaises(PermissionError):
            self.app.channels.reconnect(login(self.app, "user"), x)
        self.transport.failures.clear()
        self.app.channels.reconnect(admin, x)
        self.advance()
        self.assertEqual(self.app.channels.get(admin, x).status, "connected")
        self.transport.connections["X"].notify(
            ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED)
        )
        (pending,) = self.tasks
        self.assertEqual(pending.delay, 1)
        self.app.channels.update(admin, x, revision=2, enabled=False)
        self.assertTrue(pending.cancelled)
        pending.run()
        self.assertEqual(len(self.transport.starts), 4)
        with self.assertRaises(ValueError):
            self.app.channels.reconnect(admin, x)

    def test_sqlite_reopen_recovers_only_enabled_instances_and_isolates_failures(self) -> None:
        x, y, z = self.create("X"), self.create("Y"), self.create("Z", enable=False)
        self.app.close()
        self.transport.starts.clear()
        self.transport.failures["X"] = ChannelFailure.AUTHENTICATION
        self.app = self.open_app()
        self.assertEqual(len(self.tasks), 2)
        self.advance()
        self.advance()
        admin = login(self.app, "admin")
        self.assertEqual(self.app.channels.get(admin, x).failure, "authentication")
        self.assertEqual(self.app.channels.get(admin, y).status, "connected")
        self.assertEqual(self.app.channels.get(admin, z).status, "disabled")
        self.assertEqual(self.transport.starts, [("X", "synthetic"), ("Y", "synthetic")])
        self.app.close()
        self.transport.starts.clear()
        self.app = self.open_app(None)
        self.advance()
        self.advance()
        self.assertEqual(self.app.channels.get(admin, x).failure, "configuration")
        self.assertEqual(self.transport.starts, [])
        self.assertEqual(self.tasks, [])

    def test_probe_does_not_displace_a_receiver_or_leak_transport_errors(self) -> None:
        x = self.create("X")
        admin = login(self.app, "admin")
        self.transport.failures["X"] = ChannelFailure.AUTHENTICATION
        self.assertEqual(self.app.channels.test_connection(admin, x), "authentication")
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=admin.request_id
        )
        self.assertEqual(
            (events[-1].target_id, events[-1].result, events[-1].reason_code),
            (x, "failure", "unauthenticated"),
        )
        self.assertNotIn("synthetic", repr(events))
        self.assertEqual(self.app.channels.get(admin, x).status, "connected")
        self.assertIsNotNone(self.transport.connections["X"].receiver)
        self.assertEqual((self.tasks, self.events), ([], []))
        self.assertEqual(len(self.transport.starts), 1)

    def test_failed_commit_keeps_old_receiver_and_revision(self) -> None:
        x = self.create("X")
        admin = login(self.app, "admin")
        transaction = self.app.storage.transaction

        @contextmanager
        def fail_rotation() -> Iterator[Transaction]:
            with transaction() as tx:
                yield tx
                instance = tx.channels.get_instance(admin.scope, x)
                if instance and instance.revision > 2:
                    raise OSError("commit failed")

        with (
            patch.object(self.app.storage, "transaction", fail_rotation),
            self.assertRaises(OSError),
        ):
            self.app.channels.update(admin, x, revision=2, credentials={"app_secret": "new"})
        self.assertEqual(self.app.channels.get(admin, x).revision, 2)
        self.assertEqual(self.tasks, [])
        self.assertIsNotNone(self.transport.connections["X"].receiver)

    def test_disabling_during_handshake_keeps_other_instance_available(self) -> None:
        x = self.create("X", enable=False)
        admin = login(self.app, "admin")
        draft = self.app.create_agent("other", login(self.app, "developer"))
        self.app.bots.bind(admin, x, draft.agent_id, draft.version)
        started, resume = Event(), Event()
        self.transport.block["X"] = started, resume
        self.app.channels.update(admin, x, revision=1, enabled=True)
        thread = Thread(target=self.tasks.pop().run)
        thread.start()
        try:
            self.assertTrue(started.wait(2))
            y = self.create("Y")
            self.assertEqual(self.app.channels.get(admin, y).status, "connected")
            self.app.channels.update(admin, x, revision=2, enabled=False)
        finally:
            resume.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(self.transport.connections["X"].receiver)
        self.assertEqual(self.app.channels.get(admin, x).status, "disabled")

    def test_probe_unknown_instance_records_only_safe_failure(self) -> None:
        admin = login(self.app, "admin")
        with self.assertRaises(LookupError):
            self.app.channels.test_connection(admin, "untrusted")
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=admin.request_id
        )
        self.assertEqual((events[-1].result, events[-1].reason_code), ("failure", "not_found"))
        self.assertNotIn("untrusted", repr(events))

    def test_stop_error_does_not_leak_or_keep_other_receivers_alive(self) -> None:
        self.create("X")
        self.create("Y")
        with (
            patch.object(self.transport.connections["X"], "stop", side_effect=OSError("synthetic")),
            self.assertLogs("agent_foundry.channels.connections", level="ERROR") as alert,
        ):
            self.app.close()
        self.assertNotIn("synthetic", repr(alert.output))
        self.assertIsNone(self.transport.connections["Y"].receiver)

    def test_recovery_without_event_handler_preserves_intent_but_never_subscribes(self) -> None:
        x = self.create("X")
        self.app.close()
        self.transport.starts.clear()
        self.app = self.open_app(receive=False)
        admin = login(self.app, "admin")
        for view in (self.app.channels.get(admin, x), self.app.channels.reconnect(admin, x)):
            self.assertEqual(
                (view.enabled, view.status, view.failure), (True, "failed", "configuration")
            )
        self.assertIsNone(self.app.channels.test_connection(admin, x))
        self.assertEqual(self.tasks, [])
        self.assertEqual(self.transport.starts, [])
