from agent_foundry.channels import ExternalIdentity, IdentityRejected
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.audit import AuditAction, AuditResult
from tests.mock_accounts import login
from tests.web_client import WebHttpCase


class WebMappingsTests(WebHttpCase):
    channel_key = b"k" * 32

    def setUp(self) -> None:
        super().setUp()
        self.instances = [
            self.app.channels.create(
                login(self.app, "admin"),
                name=name,
                channel="feishu",
                application_id=app_id,
                method="websocket",
                credentials={"app_secret": "synthetic-secret"},
            )
            for name, app_id in (("客服", "app-x"), ("研发", "app-y"))
        ]

    def test_admin_selects_saved_instances_and_employees_in_current_scope(self) -> None:
        self.assertEqual(self.request("/api/channels")[0], 401)
        self.request("/api/login", {"account": "user"})
        self.assertEqual(self.request("/api/channels")[0], 403)
        _, session = self.request("/api/login", {"account": "admin"})
        status, directory = self.request("/api/channels")
        self.assertEqual(status, 200)
        self.assertEqual(directory["accounts"], session["accounts"])
        self.assertEqual(directory["scope"], "development")
        self.assertEqual(
            directory["instances"],
            [
                {
                    "instance_id": item.instance_id,
                    "name": item.name,
                    "channel": item.channel,
                    "application_id": item.application_id,
                }
                for item in self.instances
            ],
        )
        self.assertNotIn("secret", str(directory))

    def test_binding_is_masked_and_takes_effect_without_relogin(self) -> None:
        x, y = self.instances
        external = "ou_verified_sample_0035"
        first = ExternalIdentity("feishu", x.application_id, external)
        second = ExternalIdentity("feishu", y.application_id, external)
        self.request("/api/login", {"account": "admin"})
        with self.assertRaises(IdentityRejected):
            login(self.app, first)
        body = {"instance_id": x.instance_id, "external_id": external, "account": "user"}
        status, result = self.request("/api/channel-mappings/bind", body)
        self.assertEqual(status, 200)
        self.assertNotIn(external, str(result))
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(result["request_id"])
        )
        self.assertEqual(
            (events[-1].action, events[-1].result), (AuditAction.MAPPING_BIND, AuditResult.SUCCESS)
        )
        self.assertEqual(events[-1].target_id, x.instance_id)
        self.assertNotIn(external, str(events))
        self.assertEqual(login(self.app, first).principal_id, "user")
        with self.assertRaises(IdentityRejected):
            login(self.app, second)
        self.assertEqual(
            self.request(
                "/api/channel-mappings/bind",
                {**body, "instance_id": y.instance_id, "account": "tester"},
            )[0],
            200,
        )
        self.assertEqual(login(self.app, second).principal_id, "tester")
        self.request("/api/logout", {})
        self.request("/api/login", {"account": "admin"})
        status, data = self.request("/api/channel-mappings/list", {"instance_id": x.instance_id})
        self.assertEqual(status, 200)
        self.assertNotIn(external, str(data))
        rows = data["mappings"]
        assert isinstance(rows, list)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["account"], "user")
        self.assertTrue(rows[0]["external_id_hint"].endswith("0035"))

    def row_id(self, instance_id: str) -> str:
        status, data = self.request("/api/channel-mappings/list", {"instance_id": instance_id})
        self.assertEqual(status, 200)
        rows = data["mappings"]
        assert isinstance(rows, list)
        self.assertEqual(len(rows), 1)
        return str(rows[0]["mapping_id"])

    def test_correction_and_unbind_require_the_selected_instance_and_original_employee(
        self,
    ) -> None:
        from tests.mock_accounts import grant_tester

        x, y = self.instances
        external = "ou_same_external_sender"
        draft = self.app.create_agent("客服助手", login(self.app, "developer"))
        grant_tester(self.app, draft.agent_id)
        self.request("/api/login", {"account": "admin"})
        for instance in (x, y):
            self.app.bots.bind(
                login(self.app, "admin"), instance.instance_id, draft.agent_id, draft.version
            )
            status, _ = self.request(
                "/api/channel-mappings/bind",
                {
                    "instance_id": instance.instance_id,
                    "external_id": external,
                    "account": "user",
                },
            )
            self.assertEqual(status, 200)
        first = ExternalIdentity("feishu", x.application_id, external)
        second = ExternalIdentity("feishu", y.application_id, external)
        with self.assertRaises(PermissionError):
            self.app.bots.resolve(login(self.app, first), x.instance_id)
        selected = {"instance_id": x.instance_id, "mapping_id": self.row_id(x.instance_id)}
        status, _ = self.request("/api/channel-mappings/change", {**selected, "account": "tester"})
        self.assertEqual(status, 200)
        self.assertEqual(
            self.app.bots.resolve(login(self.app, first), x.instance_id).agent_id, draft.agent_id
        )
        status, stale = self.request("/api/channel-mappings/unbind", selected)
        self.assertEqual(status, 409)
        events = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(stale["request_id"])
        )
        self.assertEqual(
            (events[-1].action, events[-1].target_id, events[-1].result),
            (AuditAction.MAPPING_UNBIND, x.instance_id, AuditResult.FAILURE),
        )
        self.assertEqual(
            self.request(
                "/api/channel-mappings/unbind", {**selected, "instance_id": y.instance_id}
            )[0],
            409,
        )
        self.assertEqual(login(self.app, first).principal_id, "tester")
        selected["mapping_id"] = self.row_id(x.instance_id)
        self.assertEqual(self.request("/api/channel-mappings/unbind", selected)[0], 200)
        with self.assertRaises(IdentityRejected):
            login(self.app, first)
        self.assertEqual(login(self.app, second).principal_id, "user")
        self.assertEqual(self.request("/api/session")[1]["account"], "admin")
        tester = login(self.app, ExternalIdentity("web", self.application_id, Account.TESTER))
        self.assertEqual(self.app.bots.resolve(tester, x.instance_id).agent_id, draft.agent_id)

    def test_invalid_and_forbidden_requests_do_not_replace_existing_binding(self) -> None:
        x = self.instances[0]
        self.request("/api/login", {"account": "admin"})
        body = {
            "instance_id": x.instance_id,
            "external_id": "ou_private_sender",
            "account": "tester",
        }
        self.assertEqual(self.request("/api/channel-mappings/bind", body)[0], 200)
        selected = {"instance_id": x.instance_id, "mapping_id": self.row_id(x.instance_id)}
        for fields, expected in (
            ({"account": "user"}, 409),
            ({"account": "unknown"}, 400),
            ({"instance_id": "missing"}, 404),
            ({"scope": "other"}, 400),
        ):
            status, result = self.request("/api/channel-mappings/bind", body | fields)
            self.assertEqual(status, expected)
            self.assertNotIn(body["external_id"], str(result))
            if expected == 409:
                conflict = self.app.storage.query_audit(
                    login(self.app, "auditor"), request_id=str(result["request_id"])
                )[-1]
                self.assertEqual(
                    (conflict.action, conflict.target_id), (AuditAction.MAPPING_BIND, x.instance_id)
                )
        self.request("/api/login", {"account": "developer"})
        for action, payload in (
            ("list", {"instance_id": x.instance_id}),
            ("bind", body),
            ("change", selected | {"account": "admin"}),
            ("unbind", selected),
        ):
            status, error = self.request("/api/channel-mappings/" + action, payload)
            self.assertEqual(status, 403)
            events = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(error["request_id"])
            )
            self.assertEqual(events[-1].decision, "deny")
            self.assertNotIn(body["external_id"], str(events))
        self.assertEqual(
            self.app.mappings.list(login(self.app, "admin"), x.instance_id),
            ((body["external_id"], "tester"),),
        )
