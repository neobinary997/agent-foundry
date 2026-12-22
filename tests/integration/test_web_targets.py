import asyncio
from dataclasses import replace

from agent_foundry.channels import ExternalIdentity
from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditResult
from agent_foundry.framework.authorization import AgentAction
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, grant_tester, login
from tests.web_client import WebHttpCase


class WebTargetTest(WebHttpCase):
    retain_messages = True
    channel_key = b"k" * 32

    def test_review_requires_an_existing_instance(self) -> None:
        self.request("/api/login", {"account": "admin"})
        status, _ = self.request("/api/channel-instances/target", {"instance_id": "missing"})
        self.assertEqual(status, 404)

    def create_instance(self, name: str) -> str:
        status, result = self.request(
            "/api/channel-instances/create",
            {
                "name": name,
                "channel": "feishu",
                "application_id": name,
                "method": "websocket",
                "credentials": {"app_secret": "synthetic-secret"},
            },
        )
        self.assertEqual(status, 200)
        instance = result["instance"]
        assert isinstance(instance, dict)
        return str(instance["instance_id"])

    def bind(self, instance: str, agent: str, version: int) -> tuple[int, dict[str, object]]:
        return self.request(
            "/api/channel-instances/bind-target",
            {"instance_id": instance, "agent_id": agent, "version": version},
        )

    def test_exact_revisions_and_independent_targets(self) -> None:
        self.request("/api/login", {"account": "admin"})
        x, y = self.create_instance("app-x"), self.create_instance("app-y")
        developer = login(self.app, "developer")
        d1 = self.app.create_agent("draft", developer)
        status, bound = self.bind(x, d1.agent_id, d1.version)
        self.assertEqual(status, 200)
        self.assertEqual(bound["target"], {"agent_id": d1.agent_id, "version": d1.version})
        self.assertEqual(self.bind(y, d1.agent_id, d1.version)[0], 200)
        d2 = self.app.save_draft(d1, {"instructions": "second"}, developer)
        self.assertFalse(self.app.list_agents(login(self.app, "admin")))
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(bound["request_id"])
        )
        self.assertTrue(
            any(
                e.action == AuditAction.BOT_BIND and e.result == AuditResult.SUCCESS for e in events
            )
        )
        self.request("/api/logout", {})
        self.request("/api/login", {"account": "admin"})
        for instance in (x, y):
            status, review = self.request(
                "/api/channel-instances/target", {"instance_id": instance}
            )
            self.assertEqual(status, 200)
            self.assertEqual(review["target"], bound["target"])
            self.assertNotIn("synthetic-secret", str(review))
        self.assertEqual(self.bind(x, d2.agent_id, d2.version)[0], 200)
        missing, rejected = self.bind(x, d1.agent_id, 999999)
        self.assertEqual(missing, 404)
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(rejected["request_id"])
        )
        self.assertTrue(
            any(
                e.action == AuditAction.BOT_BIND and e.result == AuditResult.FAILURE for e in events
            )
        )
        self.assertEqual(self.bind("missing", d1.agent_id, d1.version)[0], 404)
        for instance, version in ((x, d2.version), (y, d1.version)):
            status, review = self.request(
                "/api/channel-instances/target", {"instance_id": instance}
            )
            self.assertEqual(status, 200)
            self.assertEqual(review["target"], {"agent_id": d1.agent_id, "version": version})

    def test_permissions_and_mapping_review_follow_current_grants(self) -> None:
        self.request("/api/login", {"account": "admin"})
        instance = self.create_instance("app-x")
        developer = login(self.app, "developer")
        draft = self.app.create_agent("draft", developer)
        self.assertEqual(self.bind(instance, draft.agent_id, draft.version)[0], 200)
        for external, account in (("ou_synthetic_tester", "tester"), ("ou_synthetic_user", "user")):
            self.assertEqual(
                self.request(
                    "/api/channel-mappings/bind",
                    {"instance_id": instance, "external_id": external, "account": account},
                )[0],
                200,
            )

        def employees() -> dict[str, dict[str, object]]:
            status, review = self.request(
                "/api/channel-instances/target", {"instance_id": instance}
            )
            self.assertEqual(status, 200)
            self.assertNotIn("ou_synthetic_", str(review))
            self.assertNotIn("synthetic-secret", str(review))
            rows = review["employees"]
            assert isinstance(rows, list)
            return {str(row["account"]): row for row in rows}

        before = employees()
        self.assertFalse(before["tester"]["can_debug"])
        self.assertFalse(before["tester"]["can_read_own_history"])
        self.assertFalse(before["user"]["can_debug"])
        self.assertTrue(before["user"]["can_read_own_history"])
        grant_tester(self.app, draft.agent_id)
        user = login(self.app, "user")
        self.app.grants.grant(
            login(self.app, "admin"),
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        after = employees()
        for account in ("tester", "user"):
            self.assertTrue(after[account]["can_debug"])
            self.assertTrue(after[account]["can_read_own_history"])
        tester = login(self.app, "tester")
        self.app.grants.revoke(
            login(self.app, "admin"), draft.agent_id, tester.principal_kind, tester.principal_id
        )
        self.assertFalse(employees()["tester"]["can_debug"])
        self.assertFalse(employees()["tester"]["can_read_own_history"])
        with self.assertRaises(PermissionError):
            self.app.get_draft_agent(draft, tester)
        self.request("/api/login", {"account": "user"})
        for path, body in (
            ("/api/channel-instances/target", {"instance_id": instance}),
            (
                "/api/channel-instances/bind-target",
                {"instance_id": instance, "agent_id": draft.agent_id, "version": draft.version},
            ),
        ):
            status, error = self.request(path, body)
            self.assertEqual(status, 403)
            events = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(error["request_id"])
            )
            self.assertTrue(any(event.decision == AuditDecision.DENY for event in events))
            self.assertNotIn("synthetic-secret", str(events))

    def test_grant_review_requires_management_in_the_employees_scope(self) -> None:
        draft = self.app.create_agent("draft", login(self.app, "developer"))
        admin = login(self.app, "admin")
        tester = login(self.app, "tester")
        with self.assertRaises(PermissionError):
            self.app.grants.review_actions(tester, draft.agent_id, admin)
        with self.assertRaises(PermissionError):
            self.app.grants.review_actions(admin, draft.agent_id, replace(tester, scope="other"))

    def test_mapped_employees_debug_and_read_only_their_own_history(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        user = login(self.app, "user")
        admin = login(self.app, "admin")
        self.app.grants.grant(
            admin,
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        self.request("/api/login", {"account": "admin"})
        instance = self.create_instance("app-history")
        self.assertEqual(self.bind(instance, draft.agent_id, draft.version)[0], 200)
        for account in ("tester", "user"):
            self.assertEqual(
                self.request(
                    "/api/channel-mappings/bind",
                    {
                        "instance_id": instance,
                        "external_id": "ou_history_" + account,
                        "account": account,
                    },
                )[0],
                200,
            )
        status, review = self.request("/api/channel-instances/target", {"instance_id": instance})
        self.assertEqual(status, 200)
        rows = review["employees"]
        assert isinstance(rows, list)
        self.assertTrue(all(row["can_debug"] and row["can_read_own_history"] for row in rows))

        tester = login(self.app, ExternalIdentity("feishu", "app-history", "ou_history_tester"))
        user = login(self.app, ExternalIdentity("feishu", "app-history", "ou_history_user"))

        async def exercise() -> None:
            handles = []
            for actor in (tester, user):
                entry = self.app.get_draft_agent(draft, actor)
                handle = await entry.execute("synthetic-private-message", actor)
                await self.app.wait(handle.id, actor)
                handles.append(handle)
                self.assertTrue(self.app.history.list_messages(handle.session_id, actor))
            with self.assertRaises(PermissionError):
                self.app.history.list_messages(handles[0].session_id, user)
            self.app.grants.revoke(
                admin, draft.agent_id, tester.principal_kind, tester.principal_id
            )
            with self.assertRaises(PermissionError):
                self.app.get_draft_agent(draft, tester)
            with self.assertRaises(PermissionError):
                self.app.history.list_messages(handles[0].session_id, tester)
            self.assertTrue(self.app.history.list_messages(handles[1].session_id, user))

        asyncio.run(exercise())
        events = self.app.storage.query_audit(login(self.app, "auditor"))
        self.assertNotIn("synthetic-private-message", str(events))
