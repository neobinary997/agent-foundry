import base64
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.channels.adapters import ChannelRegistry
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.channels.feishu.adapter import FEISHU
from agent_foundry.framework.channel_credentials import ChannelCredentials, CredentialUnavailable
from agent_foundry.framework.channel_instances import ChannelView
from tests.contracts.test_channel_adapters import Loopback
from tests.mock_accounts import login


def offline() -> ChannelOptions:
    registry = ChannelRegistry()
    registry.register(FEISHU, Loopback())
    return ChannelOptions(adapters=registry)


class ChannelManagementTests(unittest.TestCase):
    def open_app(
        self, backend: StorageBackend, key: bytes | None = b"k" * 32, *, real_adapter: bool = False
    ) -> Application[object]:
        path = None
        if backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "app.sqlite"
        app = start(
            backend,
            sqlite_path=path,
            identity_source=MockIdentitySource(),
            channel_key=key,
            channel_options=ChannelOptions() if real_adapter else offline(),
        )
        self.addCleanup(app.close)
        return app

    def test_only_admin_can_create_and_read_in_scope(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self.open_app(backend)
                denied = login(app, "developer")
                with self.assertRaises(PermissionError):
                    app.channels.create(
                        denied,
                        name="X",
                        channel="feishu",
                        application_id="test-app",
                        method="websocket",
                        credentials={"app_secret": "sample-secret"},
                    )
                self.assertEqual(app.channels.list(login(app, "admin")), ())
                (event,) = app.storage.query_audit(
                    login(app, "auditor"), request_id=denied.request_id
                )
                self.assertEqual(event.decision, "deny")
                self.assertNotIn("sample-secret", repr(event))

    def test_create_returns_only_readable_configuration(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self.open_app(backend)
                admin = login(app, "admin")
                item = app.channels.create(
                    admin,
                    name="X",
                    channel="feishu",
                    application_id="test-app",
                    method="websocket",
                    credentials={"app_secret": "sample-secret"},
                )
                self.assertFalse(item.enabled)
                self.assertTrue(item.credential_configured)
                self.assertIsNone(item.target)
                self.assertNotIn("sample-secret", repr(item))
                self.assertFalse(hasattr(item, "credential_ref"))
                self.assertEqual(app.channels.list(login(app, "admin")), (item,))
                with self.assertRaises(PermissionError):
                    app.channels.get(login(app, "user"), item.instance_id)
                with self.assertRaises(ValueError):
                    app.channels.create(
                        login(app, "admin"),
                        name="Y",
                        channel="feishu",
                        application_id="test-app",
                        method="websocket",
                        credentials={"app_secret": "second"},
                    )
                events = app.storage.query_audit(login(app, "auditor"), request_id=admin.request_id)
                self.assertEqual(events[-1].target_id, item.instance_id)
                self.assertEqual(events[-1].result, "success")
                self.assertNotIn("sample-secret", repr(events))
                with app.storage.transaction() as tx:
                    stored = tx.channels.get_instance(admin.scope, item.instance_id)
                    assert stored is not None
                    ciphertext = tx.channels.get_credential(stored.credential_ref)
                    assert ciphertext is not None
                    self.assertNotIn(b"sample-secret", ciphertext)

    def create_instance(self, app: Application[object]) -> ChannelView:
        return app.channels.create(
            login(app, "admin"),
            name="X",
            channel="feishu",
            application_id="app",
            method="websocket",
            credentials={"app_secret": "synthetic-one"},
        )

    def test_replacement_rotates_reference_and_blank_keeps_original(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self.open_app(backend)
                item = self.create_instance(app)
                admin = login(app, "admin")
                with app.storage.transaction() as tx:
                    old = tx.channels.get_instance(admin.scope, item.instance_id)
                    assert old is not None
                renamed = app.channels.update(
                    admin,
                    item.instance_id,
                    revision=1,
                    name="renamed",
                    credentials={"app_secret": ""},
                )
                self.assertEqual((renamed.revision, renamed.name), (2, "renamed"))
                vault = ChannelCredentials(b"k" * 32)
                with app.storage.transaction() as tx:
                    current = tx.channels.get_instance(admin.scope, item.instance_id)
                    assert current is not None
                    self.assertEqual(current.credential_ref, old.credential_ref)
                    self.assertEqual(
                        vault.load(tx.channels, current), {"app_secret": "synthetic-one"}
                    )
                actor = login(app, "admin")
                updated = app.channels.update(
                    actor, item.instance_id, revision=2, credentials={"app_secret": "synthetic-two"}
                )
                self.assertEqual(updated.revision, 3)
                with app.storage.transaction() as tx:
                    current = tx.channels.get_instance(actor.scope, item.instance_id)
                    assert current is not None
                    self.assertIsNone(tx.channels.get_credential(old.credential_ref))
                    self.assertEqual(
                        vault.load(tx.channels, current), {"app_secret": "synthetic-two"}
                    )
                    with self.assertRaises(CredentialUnavailable):
                        ChannelCredentials(b"x" * 32).load(tx.channels, current)
                events = app.storage.query_audit(login(app, "auditor"), request_id=actor.request_id)
                self.assertNotIn("synthetic", repr(events))
                self.assertIn("channel.credential_replace", [event.action for event in events])

    def test_enable_requires_a_real_binding_and_the_latest_scoped_config(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self.open_app(backend)
                item = self.create_instance(app)
                key = item.instance_id
                outside = replace(login(app, "admin"), scope="outside")
                with self.assertRaises(LookupError):
                    app.channels.get(outside, key)
                with self.assertRaises(LookupError):
                    app.channels.update(outside, key, revision=1, name="wrong")
                with self.assertRaises(PermissionError):
                    app.channels.update(login(app, "developer"), key, revision=1, name="wrong")
                with self.assertRaises(ValueError):
                    app.channels.update(login(app, "admin"), key, revision=1, channel="custom_im")
                with self.assertRaises(ValueError):
                    app.channels.update(
                        login(app, "admin"), key, revision=1, application_id="other"
                    )
                with self.assertRaises(LookupError):
                    app.bots.bind(login(app, "admin"), key, "missing-agent", 1)
                with self.assertRaises(LookupError):
                    app.channels.update(login(app, "admin"), key, revision=1, enabled=True)
                self.assertEqual(app.channels.get(login(app, "admin"), key), item)
                draft = app.create_agent("助手", login(app, "developer"))
                app.bots.bind(login(app, "admin"), key, draft.agent_id, draft.version)
                enabled = app.channels.update(login(app, "admin"), key, revision=1, enabled=True)
                self.assertTrue(enabled.enabled)
                assert enabled.target is not None
                self.assertEqual(enabled.target.agent_id, draft.agent_id)
                with self.assertRaises(ValueError):
                    app.channels.update(login(app, "admin"), key, revision=1, name="stale")

    def test_sqlite_reopens_and_missing_or_wrong_key_fails_closed(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "channels.sqlite"

        def reopen(key: bytes | None) -> Application[object]:
            app = start(
                StorageBackend.SQLITE,
                sqlite_path=path,
                identity_source=MockIdentitySource(),
                channel_key=key,
            )
            self.addCleanup(app.close)
            return app

        with self.assertRaises(CredentialUnavailable):
            self.create_instance(reopen(None))
        first = reopen(b"k" * 32)
        item = self.create_instance(first)
        first.close()
        for key in (None, b"x" * 32):
            app = reopen(key)
            with self.assertRaises(CredentialUnavailable) as caught:
                app.channels.update(
                    login(app, "admin"),
                    item.instance_id,
                    revision=1,
                    credentials={"app_secret": "new-private-value"},
                )
            self.assertIsNone(caught.exception.__context__)
            self.assertNotIn("new-private-value", str(caught.exception))
            app.close()
        restored = reopen(b"k" * 32)
        self.assertEqual(restored.channels.get(login(restored, "admin"), item.instance_id), item)
        self.assertEqual(
            restored.channels.update(
                login(restored, "admin"), item.instance_id, revision=1, name="Y"
            ).name,
            "Y",
        )

    def test_missing_key_allows_stopping_but_not_starting(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "shutdown.sqlite"
        app = start(
            StorageBackend.SQLITE,
            sqlite_path=path,
            channel_options=offline(),
            identity_source=MockIdentitySource(),
            channel_key=b"k" * 32,
        )
        self.addCleanup(app.close)
        item = self.create_instance(app)
        draft = app.create_agent("助手", login(app, "developer"))
        app.bots.bind(login(app, "admin"), item.instance_id, draft.agent_id, draft.version)
        app.channels.update(login(app, "admin"), item.instance_id, revision=1, enabled=True)
        app.close()

        reopened = start(
            StorageBackend.SQLITE,
            sqlite_path=path,
            identity_source=MockIdentitySource(),
            channel_options=offline(),
        )
        self.addCleanup(reopened.close)
        stopped = reopened.channels.update(
            login(reopened, "admin"),
            item.instance_id,
            revision=2,
            enabled=False,
        )
        self.assertFalse(stopped.enabled)
        with self.assertRaises(CredentialUnavailable):
            reopened.channels.update(
                login(reopened, "admin"),
                item.instance_id,
                revision=3,
                enabled=True,
            )

    def test_web_deployment_key_is_explicit_and_invalid_input_cannot_unlock_credentials(
        self,
    ) -> None:
        from agent_foundry.__main__ import channel_key

        key = b"t" * 32
        self.assertEqual(channel_key(base64.b64encode(key).decode()), key)
        for value in (None, "", "not-base64", "YQ=="):
            self.assertIsNone(channel_key(value))

    def test_probe_works_before_binding_and_does_not_change_intent(self) -> None:
        app = self.open_app(StorageBackend.MEMORY)
        item = self.create_instance(app)
        with self.assertRaises(PermissionError):
            app.channels.test_connection(login(app, "user"), item.instance_id)
        actor = login(app, "admin")
        self.assertIsNone(app.channels.test_connection(actor, item.instance_id))
        self.assertEqual(app.channels.get(actor, item.instance_id), item)
        events = app.storage.query_audit(login(app, "auditor"), request_id=actor.request_id)
        self.assertIn(("channel.test", "success"), [(e.action, e.result) for e in events])

    def test_rejected_probe_audits_only_the_registered_instance(self) -> None:
        from unittest.mock import patch

        app = self.open_app(StorageBackend.MEMORY, real_adapter=True)
        item = self.create_instance(app)
        actor = login(app, "admin")
        with app.storage.transaction() as tx:
            instance = tx.channels.get_instance(actor.scope, item.instance_id)
            assert instance is not None
            credentials = ChannelCredentials(b"k" * 32).load(tx.channels, instance)
        with patch("http.client.HTTPSConnection") as https:
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"code":10003}'
            with self.assertRaises(PermissionError):
                app.adapters.resolve(instance.channel).test_connection(instance, credentials)
        events = app.storage.query_audit(login(app, "auditor"))
        (rejected,) = [event for event in events if event.action == "channel.access"]
        self.assertEqual((rejected.principal_id, rejected.target_id), ("feishu", item.instance_id))
        self.assertNotIn("synthetic-one", repr(rejected))
