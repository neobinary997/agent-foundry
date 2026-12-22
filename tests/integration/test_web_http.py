import http.cookiejar
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from unittest.mock import patch

from agent_foundry.bootstrap import Application
from agent_foundry.channels import ExternalIdentity, MockIdentitySource, TrustedIdentity
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.audit import AuditDecision
from agent_foundry.framework.authorization import PrincipalKind
from tests.mock_accounts import login
from tests.web_client import CONTRACT, WebHttpCase


class WebBindingTest(WebHttpCase):
    def identity_source(self) -> MockIdentitySource:
        return MockIdentitySource(
            bindings=[
                (ExternalIdentity("web", "other-console", "admin"), Account.ADMIN),
                (ExternalIdentity("web", self.application_id, "developer"), Account.TESTER),
            ]
        )

    def test_session_displays_the_employee_authorized_by_the_binding(self) -> None:
        status, session = self.request("/api/login", {"account": "developer"})
        self.assertEqual(status, 200)
        self.assertEqual(session["account"], "tester")
        self.assertEqual(self.request("/api/session")[1]["account"], "tester")
        status, error = self.request("/api/agents", {"name": "test"})
        self.assertEqual(status, 403)
        (denial,) = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(error["request_id"])
        )
        self.assertEqual(denial.principal_id, "tester")

    def test_login_requires_a_binding_for_this_application(self) -> None:
        status, error = self.request("/api/login", {"account": "admin"})
        self.assertEqual(status, 401)
        self.assertIsNone(self.request("/api/session")[1]["account"])
        self.assertEqual(self.request("/api/agents", {"name": "test"})[0], 401)
        (denial,) = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(error["request_id"])
        )
        self.assertEqual(denial.principal_kind, PrincipalKind.SERVICE)
        self.assertEqual(denial.principal_id, "web")
        self.assertNotIn("admin", str((error, denial)))


class WebHttpTest(WebHttpCase):
    def test_non_employee_identity_cannot_replace_the_current_session(self) -> None:
        self.assertEqual(self.request("/api/login", {"account": "tester"})[0], 200)
        for identity in (
            TrustedIdentity(PrincipalKind.USER, "unknown-private", "development"),
            TrustedIdentity(PrincipalKind.SERVICE, "admin", "development"),
        ):
            with patch.object(self.app.identity_source, "identify", return_value=identity):
                status, error = self.request("/api/login", {"account": "admin"})
                self.assertEqual(status, 401)
                self.assertNotIn(identity.principal_id, str(error))
            self.assertEqual(self.request("/api/session")[1]["account"], "tester")

    def test_identity_source_failure_rejects_existing_session_and_login(self) -> None:
        self.assertEqual(self.request("/api/login", {"account": "admin"})[0], 200)
        auditor = login(self.app, "auditor")
        with patch.object(self.app.identity_source, "identify", side_effect=OSError("private")):
            for path, body in (
                ("/api/session", None),
                ("/api/agents", {"name": "test"}),
                ("/api/login", {"account": "admin"}),
            ):
                status, error = self.request(path, body)
                self.assertEqual(status, 401)
                (denial,) = self.app.storage.query_audit(
                    auditor, request_id=str(error["request_id"])
                )
                self.assertEqual(denial.decision, AuditDecision.DENY)
                self.assertEqual(denial.principal_kind, PrincipalKind.SERVICE)
                self.assertNotIn("private", str((error, denial)))

    def test_switch_invalidates_the_previous_admin_session(self) -> None:
        self.assertEqual(self.request("/api/login", {"account": "admin"})[0], 200)
        previous = http.cookiejar.CookieJar()
        for cookie in self.cookies:
            previous.set_cookie(cookie)
        self.assertTrue(len(previous))
        self.assertEqual(self.request("/api/login", {"account": "tester"})[0], 200)
        self.assertEqual(self.request("/api/agents", {"name": "test"})[0], 403)
        stale = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(previous))
        with patch.object(self, "client", stale):
            self.assertIsNone(self.request("/api/session")[1]["account"])
            self.assertEqual(self.request("/api/agents", {"name": "test"})[0], 401)

    def test_rejections_before_dispatch_are_audited_without_trusting_input(self) -> None:
        for path, body in (
            ("/api/login", {"account": "unknown-private"}),
            ("/api/agents", {"name": "unknown-private"}),
        ):
            status, result = self.request(path, body)
            self.assertIn(status, (400, 401))
            (denial,) = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(result["request_id"])
            )
            self.assertEqual(denial.decision, AuditDecision.DENY)
            self.assertEqual(denial.principal_kind, PrincipalKind.SERVICE)
            self.assertNotIn("unknown-private", str(denial))
            self.assertIsNone(denial.run_id)

    def test_live_openapi_matches_frontend_snapshot(self) -> None:
        with self.client.open(self.base + "/openapi.json", timeout=5) as response:
            schema = json.load(response)
        self.assertEqual(schema, CONTRACT, "运行 make openapi 更新前端使用的契约")
        self.assertEqual(schema["paths"]["/api/agents"]["post"]["security"], [{"session": []}])
        for path in ("/api/login", "/api/logout", "/api/agents"):
            responses = schema["paths"][path]["post"]["responses"]
            self.assertIn("400", responses)
            self.assertNotIn("422", responses)

    def test_validation_rejects_extra_fields_without_echo(self) -> None:
        for path, payload in (
            ("/api/login", {"account": "admin", "role": "synthetic-detail"}),
            ("/api/login", {"account": 1}),
            ("/api/logout", {"account": "admin"}),
        ):
            with self.subTest(path=path):
                status, error = self.request(path, payload)
                self.assertEqual(status, 400)
                self.assertNotIn("synthetic-detail", str(error))
        self.assertIsNone(self.request("/api/session")[1]["account"])

    def test_internal_failure_is_traceable_without_details(self) -> None:
        self.request("/api/login", {"account": "admin"})
        with (
            patch.object(Application, "create_agent", side_effect=RuntimeError("synthetic-detail")),
            self.assertLogs("agent_foundry.channels.http.server", level="ERROR") as logs,
        ):
            status, error = self.request("/api/agents", {"name": "test"})
        self.assertEqual(status, 500)
        self.assertIn(str(error["request_id"]), logs.output[0])
        self.assertNotIn("synthetic-detail", str((error, logs.output)))

    def test_switch_and_authorize(self) -> None:
        status, initial = self.request("/api/session")
        self.assertEqual(status, 200)
        self.assertIsNone(initial["account"])
        accounts = ["admin", "developer", "tester", "user", "auditor"]
        self.assertEqual(initial["accounts"], accounts)
        ids = {initial["request_id"]}
        created = set()
        for account in accounts:
            status, session = self.request("/api/login", {"account": account})
            self.assertEqual(status, 200)
            self.assertEqual(session["account"], account)
            ids.add(session["request_id"])
            self.assertEqual(self.request("/api/session")[1]["account"], account)
            status, result = self.request("/api/agents", {"name": "test"})
            if account in {"admin", "developer"}:
                self.assertEqual(status, 200)
                created.add(result["agent_id"])
            else:
                self.assertEqual(status, 403)
            status, logout = self.request("/api/logout", {})
            self.assertEqual(status, 200)
            self.assertIsNone(logout["account"])
            ids.add(logout["request_id"])
        self.assertEqual(len(ids), 11)
        with self.app.storage.transaction() as tx:
            self.assertEqual({agent.agent_id for agent in tx.agents.list_agents()}, created)
        self.request("/api/login", {"account": "tester"})
        status, invalid = self.request("/api/agents", {"name": "test", "account": "admin"})
        self.assertEqual(status, 400)
        (spoof,) = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(invalid["request_id"])
        )
        self.assertEqual(spoof.principal_id, "tester")
        status, denial = self.request("/api/agents", {"name": "test"})
        self.assertEqual(status, 403)
        (event,) = self.app.storage.query_audit(
            login(self.app, "auditor"), request_id=str(denial["request_id"])
        )
        self.assertEqual(event.principal_id, "tester")
        self.assertEqual(event.scope, "development")
        self.request("/api/logout", {})
        self.assertEqual(self.request("/api/agents", {"name": "test"})[0], 401)

    def test_invalid_login(self) -> None:
        status, error = self.request("/api/login", {"account": "unknown"})
        self.assertEqual(status, 400)
        self.assertIn("request_id", error)
        self.assertIn("error", error)

    def test_static_and_safe_errors(self) -> None:
        (Path(self.directory.name) / "index.html").write_text("<h1>后台</h1>", encoding="utf-8")
        with self.client.open(self.base + "/agents") as response:
            self.assertEqual(response.read().decode(), "<h1>后台</h1>")
        status, error = self.request("/api/agents", {"name": "secret-value"})
        self.assertEqual(status, 401)
        self.assertEqual(set(error), {"error", "request_id"})
        self.assertNotIn("secret-value", str(error))
        self.assertNotEqual(error["request_id"], self.request("/api/session")[1]["request_id"])

    def test_original_cli(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "agent_foundry", "--storage", "memory"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
