from collections.abc import Callable
from unittest.mock import patch

from agent_foundry.channels.adapters import ChannelFailure, ChannelRegistry
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.channels.feishu.adapter import FEISHU
from tests.integration.test_channel_connections import Task, Transport
from tests.mock_accounts import login
from tests.web_client import WebHttpCase


class UnconfiguredChannelTest(WebHttpCase):
    def test_missing_key_rejects_save_without_logging_credentials(self) -> None:
        self.request("/api/login", {"account": "admin"})
        with self.assertLogs("agent_foundry.channels.http.server", level="ERROR") as logs:
            status, result = self.request(
                "/api/channel-instances/create",
                {
                    "name": "test",
                    "channel": "feishu",
                    "application_id": "app-missing",
                    "method": "websocket",
                    "credentials": {"app_secret": "synthetic-unavailable"},
                },
            )
        self.assertEqual(status, 500)
        self.assertIn(str(result["request_id"]), str(logs.output))
        self.assertNotIn("synthetic-unavailable", str((result, logs.output)))
        self.assertEqual(self.request("/api/channel-instances")[1]["instances"], [])


class WebInstancesTest(WebHttpCase):
    channel_key = b"k" * 32

    def setUp(self) -> None:
        self.transport = Transport()
        self.tasks: list[Task] = []
        registry = ChannelRegistry()
        registry.register(FEISHU, self.transport)
        self.channel_options = ChannelOptions(
            adapters=registry, schedule=self.schedule, receive=lambda event: None
        )
        super().setUp()

    def schedule(self, delay: float, run: Callable[[], None]) -> Task:
        task = Task(delay, run)
        self.tasks.append(task)
        return task

    def create(self, app_id: str) -> dict[str, object]:
        status, result = self.request(
            "/api/channel-instances/create",
            {
                "name": app_id,
                "channel": "feishu",
                "application_id": app_id,
                "method": "websocket",
                "credentials": {"app_secret": "synthetic-secret"},
            },
        )
        self.assertEqual(status, 200)
        self.assertNotIn("synthetic-secret", str(result))
        instance = result["instance"]
        assert isinstance(instance, dict)
        return instance

    def test_admin_catalog_includes_registered_fields_and_no_instances(self) -> None:
        self.request("/api/login", {"account": "admin"})
        status, catalog = self.request("/api/channel-instances")
        self.assertEqual(status, 200)
        self.assertEqual(catalog["instances"], [])
        self.assertIn("app_secret", str(catalog["types"]))
        self.assertIn("websocket", str(catalog["types"]))

    def test_create_duplicate_update_probe_and_credential_rotation(self) -> None:
        self.request("/api/login", {"account": "admin"})
        x, y = self.create("app-x"), self.create("app-y")
        self.assertNotEqual(x["instance_id"], y["instance_id"])
        self.assertFalse(x["enabled"])
        self.assertIsNone(x["target"])
        self.assertTrue(x["credential_configured"])
        status, duplicate = self.request(
            "/api/channel-instances/create",
            {
                "name": "duplicate",
                "channel": "feishu",
                "application_id": "app-x",
                "method": "websocket",
                "credentials": {"app_secret": "duplicate-secret"},
            },
        )
        self.assertEqual(status, 409)
        self.assertNotIn("duplicate-secret", str(duplicate))
        update = {
            "instance_id": x["instance_id"],
            "revision": x["revision"],
            "name": "renamed",
            "method": "websocket",
            "credentials": {"app_secret": ""},
        }
        status, result = self.request("/api/channel-instances/update", update)
        self.assertEqual(status, 200)
        self.assertEqual(self.request("/api/channel-instances/update", update)[0], 409)
        target = {"instance_id": x["instance_id"]}
        with patch.object(
            self.transport, "test_connection", wraps=self.transport.test_connection
        ) as probe_call:
            self.assertIsNone(self.request("/api/channel-instances/test", target)[1]["failure"])
            self.assertEqual(probe_call.call_args.args[1]["app_secret"], "synthetic-secret")
        self.transport.failures["app-x"] = ChannelFailure.AUTHENTICATION
        status, probe = self.request("/api/channel-instances/test", target)
        self.assertEqual(status, 200)
        self.assertEqual(probe["failure"], "authentication")
        self.assertNotIn("synthetic-secret", str(probe))
        self.transport.failures.clear()
        updated = result["instance"]
        assert isinstance(updated, dict)
        update.update(
            revision=updated["revision"], credentials={"app_secret": "replacement-secret"}
        )
        status, result = self.request("/api/channel-instances/update", update)
        self.assertEqual(status, 200)
        self.assertNotIn("replacement-secret", str(result))
        with patch.object(
            self.transport, "test_connection", wraps=self.transport.test_connection
        ) as probe_call:
            self.assertEqual(self.request("/api/channel-instances/test", target)[0], 200)
            self.assertEqual(probe_call.call_args.args[1]["app_secret"], "replacement-secret")
        status, catalog = self.request("/api/channel-instances")
        self.assertEqual(status, 200)
        instances = catalog["instances"]
        assert isinstance(instances, list)
        self.assertEqual(len(instances), 2)
        self.assertNotIn("secret", str(catalog["instances"]))
        self.assertEqual(self.transport.starts, [])
        events = self.app.storage.query_audit(login(self.app, "auditor"))
        for secret in ("synthetic-secret", "duplicate-secret", "replacement-secret"):
            self.assertNotIn(secret, str(events))

    def test_permission_target_and_connection_lifecycle(self) -> None:
        self.request("/api/login", {"account": "admin"})
        x = self.create("app-x")
        target = {"instance_id": x["instance_id"]}
        enable = {**target, "revision": x["revision"], "enabled": True}
        self.assertEqual(self.request("/api/channel-instances/enable", enable)[0], 404)
        admin = login(self.app, "admin")
        draft = self.app.create_agent("test", login(self.app, "developer"))
        self.app.bots.bind(admin, str(x["instance_id"]), draft.agent_id, draft.version)
        self.request("/api/login", {"account": "user"})
        self.assertEqual(self.request("/api/channel-instances")[0], 403)
        for action, body in (
            (
                "create",
                {
                    "name": "x",
                    "channel": "feishu",
                    "application_id": "new",
                    "method": "websocket",
                    "credentials": {"app_secret": "private"},
                },
            ),
            ("update", {**target, "revision": x["revision"], "name": "x", "method": "websocket"}),
            ("enable", enable),
            ("test", target),
            ("reconnect", target),
        ):
            with self.subTest(action=action):
                status, error = self.request("/api/channel-instances/" + action, body)
                self.assertEqual(status, 403)
                self.assertNotIn("private", str(error))
        self.request("/api/login", {"account": "admin"})
        status, result = self.request("/api/channel-instances/enable", enable)
        self.assertEqual(status, 200)
        instance = result["instance"]
        assert isinstance(instance, dict)
        self.assertTrue(instance["enabled"])
        self.tasks.pop(0).run()
        instances = self.request("/api/channel-instances")[1]["instances"]
        assert isinstance(instances, list)
        self.assertEqual(instances[0]["status"], "connected")
        self.assertEqual(self.request("/api/channel-instances/reconnect", target)[0], 200)
        self.tasks.pop(0).run()
        enable.update(revision=instance["revision"], enabled=False)
        self.assertEqual(self.request("/api/channel-instances/enable", enable)[0], 200)
        self.assertIsNone(self.transport.connections["app-x"].receiver)
        self.assertEqual(self.request("/api/channel-instances/enable", enable)[0], 409)
