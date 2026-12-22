from collections.abc import Callable
from dataclasses import replace

from agent_foundry.channels.adapters import AuthenticatedMessage
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.integration.test_channel_connections import Task
from tests.offline_console import OfflineFeishu, register_offline_runtime
from tests.web_client import WebHttpCase


class OfflineConsoleTest(WebHttpCase):
    channel_key = b"k" * 32
    retain_messages = True
    retain_native_history = True

    def setUp(self) -> None:
        self.feishu = OfflineFeishu()
        self.tasks: list[Task] = []
        self.channel_options = replace(self.feishu.options(), schedule=self.schedule)
        super().setUp()
        register_offline_runtime(self.app)

    def schedule(self, delay: float, run: Callable[[], None]) -> Task:
        task = Task(delay, run)
        self.tasks.append(task)
        return task

    def connect(self) -> None:
        (task,) = self.tasks
        self.tasks.clear()
        self.assertEqual(task.delay, 0)
        self.assertFalse(task.cancelled)
        task.run()

    def reopen(self) -> None:
        self.stop_web()
        self.feishu.connections.clear()
        self.start_web()
        register_offline_runtime(self.app)
        self.connect()
        engine = self.app.runtimes.resolve("offline")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 0)

    def api(self, path: str, body: object | None = None) -> dict[str, object]:
        status, result = self.request("/api/" + path, body)
        self.assertEqual(status, 200, path)
        return result

    def test_empty_console(self) -> None:
        self.assertIsNone(self.api("session")["account"])
        self.api("login", {"account": "admin"})
        for path, key in (
            ("channel-instances", "instances"),
            ("models", "models"),
            ("agents", "agents"),
            ("history/recent", "runs"),
        ):
            self.assertEqual(self.api(path)[key], [])
        self.assertFalse(self.feishu.connections)

    def configure_draft(self) -> dict[str, object]:
        self.api("login", {"account": "admin"})
        service = self.api(
            "models/save",
            {
                "name": "测试模型",
                "protocol": "simulated",
                "model": "offline",
                "endpoint": "https://model.invalid/v1",
                "credential_ref": "env:OFFLINE_MODEL",
            },
        )["service"]
        assert isinstance(service, dict)
        binding = {"resource_id": service["resource_id"], "revision": service["revision"]}
        agent = self.api("agents", {"name": "验收助手"})
        key = {"agent_id": agent["agent_id"]}
        self.api("agents/grant", {**key, "account": "tester"})
        draft = self.api(
            "agents/save",
            {
                **key,
                "version": 1,
                "instructions": "仅按提供材料回答",
                "engine": "offline",
                "binding": binding,
            },
        )
        self.assertEqual(draft["binding"], binding)
        return {**key, "version": draft["version"]}

    def enable(self, app_id: str, target: dict[str, object]) -> dict[str, object]:
        instance = self.api(
            "channel-instances/create",
            {
                "name": app_id,
                "channel": "feishu",
                "application_id": app_id,
                "method": "websocket",
                "credentials": {"app_secret": "synthetic"},
            },
        )["instance"]
        assert isinstance(instance, dict)
        self.assertFalse(instance["enabled"])
        self.assertNotIn(app_id, self.feishu.connections)
        key = {"instance_id": instance["instance_id"]}
        self.assertIsNone(self.api("channel-instances/test", key)["failure"])
        self.api("channel-mappings/bind", {**key, "external_id": "ou-tester", "account": "tester"})
        self.api("channel-instances/bind-target", {**key, **target})
        enabled = self.api(
            "channel-instances/enable", {**key, "revision": instance["revision"], "enabled": True}
        )["instance"]
        assert isinstance(enabled, dict)
        self.connect()
        return {**key, "revision": enabled["revision"]}

    def test_two_turns_and_separate_failure(self) -> None:
        target = self.configure_draft()
        self.enable("app-X", target)
        self.assertEqual(self.feishu.exercise("app-X", self.app), 3)
        self.api("login", {"account": "tester"})
        runs = self.api("history/recent")["runs"]
        assert isinstance(runs, list)
        failure, second, first = runs
        self.assertEqual(first["session_id"], second["session_id"])
        self.assertNotEqual(first["session_id"], failure["session_id"])
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual([run["status"] for run in runs], ["FAILED", "COMPLETED", "COMPLETED"])
        key = {"session_id": first["session_id"]}
        detail = self.api("history/detail", key)
        self.assertEqual(
            (detail["agent_id"], detail["version"]), (target["agent_id"], target["version"])
        )
        messages, turns = detail["messages"], detail["runs"]
        assert isinstance(messages, list) and isinstance(turns, list)
        self.assertEqual([msg["sequence"] for msg in messages], [1, 2, 3, 4])
        self.assertEqual(
            [msg["body"] for msg in messages], ["首问", "合成回复", "追问", "合成回复"]
        )
        self.assertEqual(
            [msg["run_id"] for msg in messages], [first["run_id"]] * 2 + [second["run_id"]] * 2
        )
        self.assertEqual([turn["run_id"] for turn in turns], [first["run_id"], second["run_id"]])
        usage = self.api("history/lookup", {"request_id": turns[1]["request_id"]})["usage"]
        assert isinstance(usage, list)
        self.assertEqual(
            usage[0]["usage"],
            {"input_tokens": 12, "output_tokens": 4, "call_count": None, "cost": None},
        )
        first_reply, second_reply, notice = self.feishu.connections["app-X"].outbox
        self.assertEqual(first_reply, ("chat", "合成回复"))
        self.assertEqual(second_reply, first_reply)
        failed_query = {"request_id": notice[1].split("参考编号：")[1]}
        found = self.api("history/lookup", failed_query)
        self.assertEqual(found["session_id"], failure["session_id"])
        self.assertEqual(
            (found["failure_stage"], found["error_code"]), ("engine", "engine_failure")
        )
        self.assertNotIn("offline_failure", str((notice, found)))
        self.assertEqual(found["usage"], [])
        self.assertEqual(
            self.api("history/detail", {"session_id": failure["session_id"]})["runs"],
            [found["run"]],
        )
        self.reopen()
        self.api("login", {"account": "tester"})
        self.assertEqual(self.api("history/recent")["runs"], runs)
        self.assertEqual(self.api("history/detail", key)["messages"], messages)
        self.assertEqual(self.api("history/lookup", failed_query)["run"], found["run"])

    def test_rejected_follow_up_cannot_supply_usage_to_another_bot(self) -> None:
        target = self.configure_draft()
        self.enable("app-X", target)
        self.enable("app-Y", target)
        connection = self.feishu.connections["app-X"]
        receive = connection.receiver
        assert receive is not None
        grant = {"agent_id": target["agent_id"], "account": "tester"}

        def revoke_after_first(message: AuthenticatedMessage) -> None:
            receive(message)
            if len(connection.outbox) == 1 and message.text.startswith("/new"):
                self.api("agents/revoke", grant)

        connection.receiver = revoke_after_first
        self.assertEqual(self.feishu.exercise("app-X", self.app), 1)
        self.api("agents/grant", grant)
        self.assertEqual(self.feishu.exercise("app-Y", self.app), 3)
        self.api("login", {"account": "tester"})
        runs = self.api("history/recent")["runs"]
        assert isinstance(runs, list)
        self.assertEqual(len(runs), 4)
        turns = self.api("history/detail", {"session_id": runs[2]["session_id"]})["runs"]
        assert isinstance(turns, list)
        first = self.api("history/lookup", {"request_id": turns[0]["request_id"]})
        self.assertEqual(first["usage"], [])

    def test_auth_failure_is_local_and_restart_restores_only_enabled_instance(self) -> None:
        target = self.configure_draft()
        x = self.enable("app-X", target)
        y = self.enable("app-Y", target)
        self.api("agents/revoke", {"agent_id": target["agent_id"], "account": "tester"})
        self.assertEqual(self.feishu.exercise("app-X", self.app), 0)
        self.api("agents/grant", {"agent_id": target["agent_id"], "account": "tester"})
        active = self.feishu.connections["app-Y"]
        receive = active.receiver
        assert receive is not None
        receive(AuthenticatedMessage("app-Y", "ou-tester", "chat", "event-1", "msg-1", "正常"))
        changed = self.api(
            "channel-instances/update",
            {**x, "name": "app-X", "method": "websocket", "credentials": {"app_secret": "invalid"}},
        )["instance"]
        assert isinstance(changed, dict)
        self.connect()
        instances = self.api("channel-instances")["instances"]
        assert isinstance(instances, list)
        self.assertCountEqual(
            [
                (item["application_id"], item["enabled"], item["status"], item["failure"])
                for item in instances
            ],
            [("app-X", True, "failed", "authentication"), ("app-Y", True, "connected", None)],
        )
        receive(
            AuthenticatedMessage("app-Y", "ou-tester", "chat", "event-2", "msg-2", "故障中追问")
        )
        receive(AuthenticatedMessage("app-Y", "ou-tester", "chat", "event-3", "msg-3", "再次追问"))
        self.assertEqual(active.outbox, [("chat", "合成回复")] * 3)
        self.assertIs(self.feishu.connections["app-Y"], active)
        self.api(
            "channel-instances/enable", {**x, "revision": changed["revision"], "enabled": False}
        )
        self.reopen()
        self.api("login", {"account": "admin"})
        self.assertEqual(set(self.feishu.connections), {"app-Y"})
        self.assertEqual(self.feishu.connections["app-Y"].outbox, [])
        restored = self.api("channel-instances")["instances"]
        assert isinstance(restored, list)
        self.assertCountEqual(
            [(item["instance_id"], item["status"]) for item in restored],
            [(x["instance_id"], "disabled"), (y["instance_id"], "connected")],
        )
        for item in restored:
            self.assertEqual(item["target"], target)
            self.assertTrue(item["credential_configured"])
            rows = self.api("channel-mappings/list", {"instance_id": item["instance_id"]})[
                "mappings"
            ]
            assert isinstance(rows, list)
            self.assertEqual([row["account"] for row in rows], ["tester"])
        self.api("login", {"account": "tester"})
        sessions = self.api("history/sessions", {})["sessions"]
        assert isinstance(sessions, list)
        (session,) = sessions
        detail = self.api("history/detail", {"session_id": session["session_id"]})
        messages = detail["messages"]
        assert isinstance(messages, list)
        self.assertEqual(
            [message["body"] for message in messages],
            ["正常", "合成回复", "故障中追问", "合成回复", "再次追问", "合成回复"],
        )
