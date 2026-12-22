from unittest.mock import patch

from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditResult
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.agents import Draft
from tests.mock_accounts import login
from tests.web_client import WebHttpCase


class DraftControlsTest(WebHttpCase):
    def test_new_draft_has_no_model_or_debug_grant(self) -> None:
        self.request("/api/login", {"account": "admin"})
        _, agent = self.request("/api/agents", {"name": "空白助手"})
        key = {"agent_id": agent["agent_id"]}
        _, draft = self.request("/api/agents/draft", {**key, "version": 1})
        with self.subTest("binding"):
            self.assertIsNone(draft["binding"])
        with self.subTest("grants"):
            _, directory = self.request("/api/agents/grants", key)
            rows = directory["employees"]
            assert isinstance(rows, list)
            self.assertEqual(len(rows), 2)
            self.assertFalse(any(row["can_debug"] for row in rows))

    def model(
        self, protocol: str = "simulated", base: dict[str, object] | None = None
    ) -> dict[str, object]:
        status, result = self.request(
            "/api/models/save",
            {
                "name": "模型",
                "protocol": protocol,
                "model": "model",
                "endpoint": "https://model.invalid/v1",
                "credential_ref": "env:MODEL_TEST_KEY",
                "base": base,
            },
        )
        self.assertEqual(status, 200)
        service = result["service"]
        assert isinstance(service, dict)
        return {"resource_id": service["resource_id"], "revision": service["revision"]}

    def test_draft_binding_preserves_exact_model_and_draft_revisions(self) -> None:
        self.request("/api/login", {"account": "admin"})
        model1 = self.model()
        incompatible = self.model("responses")
        _, agent = self.request("/api/agents", {"name": "助手"})
        key = {"agent_id": agent["agent_id"]}
        status, empty = self.request("/api/agents/draft", {**key, "version": 1})
        self.assertEqual(status, 200)
        self.assertIsNone(empty["binding"])
        save = {
            **key,
            "version": 1,
            "instructions": "整理报告",
            "engine": "simulated",
            "binding": model1,
        }
        with patch.object(self.app.runtimes, "resolve", side_effect=AssertionError("保存不能推理")):
            status, d1 = self.request("/api/agents/save", save)
            self.assertEqual(status, 200)
        self.assertEqual(d1["binding"], model1)
        model2 = self.model(base=model1)
        save.update(version=d1["version"], binding=model2)
        status, d2 = self.request("/api/agents/save", save)
        self.assertEqual(status, 200)
        self.assertEqual(d2["binding"], model2)
        for draft, binding in ((d1, model1), (d2, model2)):
            status, reread = self.request("/api/agents/draft", {**key, "version": draft["version"]})
            self.assertEqual(status, 200)
            self.assertEqual(reread["binding"], binding)
        version = d1["version"]
        assert isinstance(version, int)
        reference = Draft(agent_id=str(agent["agent_id"]), version=version)
        with patch.object(self.app.runtimes, "resolve", wraps=self.app.runtimes.resolve) as resolve:
            self.app.get_draft_agent(reference, login(self.app, "admin"))
            self.assertTrue(resolve.called)
        for binding, expected in (
            (incompatible, 409),
            ({"resource_id": "missing", "revision": 1}, 404),
        ):
            self.assertEqual(
                self.request(
                    "/api/agents/save", {**save, "version": d2["version"], "binding": binding}
                )[0],
                expected,
            )
        self.assertEqual(
            self.request("/api/agents/draft", {**key, "version": d2["version"]})[1]["binding"],
            model2,
        )
        self.request("/api/login", {"account": "developer"})
        status, owned = self.request("/api/agents", {"name": "开发草稿"})
        self.assertEqual(status, 200)
        owned_key = {"agent_id": owned["agent_id"], "version": 1}
        status, edited = self.request(
            "/api/agents/save",
            {**owned_key, "instructions": "整理", "engine": "simulated", "binding": model1},
        )
        self.assertEqual(status, 200)
        self.assertEqual(edited["binding"], model1)
        self.assertNotIn("credential_ref", str(edited))
        self.assertNotIn("endpoint", str(edited))
        self.assertEqual(self.request("/api/models")[0], 403)

    def test_instruction_edit_keeps_pinned_revision_until_explicitly_cleared(self) -> None:
        self.request("/api/login", {"account": "admin"})
        _, created = self.request("/api/agents", {"name": "版本验收"})
        key = {"agent_id": created["agent_id"]}
        model = self.model()
        first = {**key, "engine": "simulated", "version": 1, "instructions": "旧指令"}
        status, d1 = self.request("/api/agents/save", {**first, "binding": model})
        self.assertEqual(status, 200)
        self.model(base=model)
        change = {**first, "version": d1["version"], "instructions": "新指令"}
        status, d2 = self.request("/api/agents/save", change)
        self.assertEqual(status, 200)
        self.assertEqual(d2["binding"], model)
        status, cleared = self.request(
            "/api/agents/save", {**change, "version": d2["version"], "binding": None}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(cleared["binding"])
        for version, instructions in ((d1["version"], "旧指令"), (d2["version"], "新指令")):
            status, draft = self.request("/api/agents/draft", {**key, "version": version})
            self.assertEqual(status, 200)
            self.assertEqual(draft["instructions"], instructions)
            self.assertEqual(draft["binding"], model)

    def test_grants_are_scoped_independent_and_do_not_publish(self) -> None:
        self.request("/api/login", {"account": "admin"})
        _, agent = self.request("/api/agents", {"name": "授权助手"})
        key = {"agent_id": agent["agent_id"]}

        def directory() -> dict[str, dict[str, object]]:
            status, result = self.request("/api/agents/grants", key)
            self.assertEqual(status, 200)
            self.assertEqual(result["scope"], login(self.app, "admin").scope)
            rows = result["employees"]
            assert isinstance(rows, list)
            return {str(row["account"]): row for row in rows}

        before = directory()
        self.assertFalse(before["tester"]["can_debug"])
        self.assertFalse(before["tester"]["can_read_own_history"])
        self.assertTrue(before["user"]["can_read_own_history"])
        for account in ("tester", "user"):
            status, change = self.request("/api/agents/grant", {**key, "account": account})
            self.assertEqual(status, 200)
            events = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(change["request_id"])
            )
            successful = [
                e
                for e in events
                if e.action == AuditAction.AGENT_GRANT and e.result == AuditResult.SUCCESS
            ]
            self.assertEqual(len(successful), 1)
            grant = self.app.grants.current_grant(login(self.app, account), str(agent["agent_id"]))
            assert grant is not None
            self.assertEqual(successful[0].grant_id, grant.grant_id)
            self.assertEqual(grant.actions, {AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY})
        self.request("/api/logout", {})
        self.request("/api/login", {"account": "admin"})
        after = directory()
        for account in ("tester", "user"):
            self.assertTrue(after[account]["can_debug"])
            self.assertTrue(after[account]["can_read_own_history"])
            self.assertTrue(after[account]["granted"])
        self.assertEqual(self.request("/api/agents/revoke", {**key, "account": "tester"})[0], 200)
        after = directory()
        self.assertFalse(after["tester"]["can_debug"])
        self.assertFalse(after["tester"]["can_read_own_history"])
        self.assertTrue(after["user"]["can_debug"])
        self.assertTrue(after["user"]["can_read_own_history"])
        self.request("/api/login", {"account": "user"})
        for path, body in (
            ("/api/agents/grants", key),
            ("/api/agents/grant", {**key, "account": "user"}),
            ("/api/agents/revoke", {**key, "account": "user"}),
            ("/api/agents/save", {**key, "version": 1, "instructions": "x", "engine": None}),
        ):
            status, error = self.request(path, body)
            self.assertEqual(status, 403)
            events = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(error["request_id"])
            )
            self.assertTrue(any(e.decision == AuditDecision.DENY for e in events))
        self.request("/api/login", {"account": "admin"})
        self.assertEqual(self.request("/api/agents/revoke", {**key, "account": "user"})[0], 200)
        after = directory()
        self.assertFalse(after["user"]["can_debug"])
        self.assertTrue(after["user"]["can_read_own_history"])
        user = login(self.app, "user")
        self.assertNotIn("agent.edit", user.permissions)
        self.assertNotIn("agent.invoke", user.permissions)
        self.assertEqual(self.app.list_agents(user), ())
