from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login
from tests.web_client import WebHttpCase


class WebAuditTest(WebHttpCase):
    retain_messages = True

    def test_submission_denial_and_read_permission_are_independent(self) -> None:
        self.assertEqual(self.request("/api/audit/query", {})[0], 401)
        draft = configure_agent(self.app, "simulated", CONFIG, "敏感指令样例")
        self.request("/api/login", {"account": "tester"})
        body = {"agent_id": draft.agent_id, "version": draft.version, "message": "私有材料样例"}
        status, run = self.request("/api/agents/debug", body)
        self.assertEqual(status, 200)
        status, denied = self.request("/api/audit/query", {"request_id": run["request_id"]})
        self.assertEqual(status, 403)
        self.request("/api/login", {"account": "user"})
        status, rejected = self.request("/api/agents/debug", body)
        self.assertEqual(status, 403)
        self.request("/api/login", {"account": "auditor"})
        self.assertEqual(self.request("/api/agents")[0], 403)
        self.assertEqual(self.request("/api/channel-instances")[0], 403)
        status, page = self.request("/api/audit/query", {"request_id": run["request_id"]})
        self.assertEqual(status, 200)
        rows = page["records"]
        assert isinstance(rows, list)
        self.assertTrue(rows)
        self.assertEqual({r["request_id"] for r in rows}, {run["request_id"]})
        self.assertEqual({r["principal_id"] for r in rows}, {"tester"})
        self.assertEqual({r["scope"] for r in rows}, {login(self.app, "tester").scope})
        self.assertTrue(
            any(
                r["action"] == "run.submit"
                and r["result"] == "success"
                and r["run_id"] == run["run_id"]
                and r["session_id"] == run["session_id"]
                for r in rows
            )
        )
        for private in (
            "敏感指令样例",
            "私有材料样例",
            "合成回复",
            CONFIG.credential_ref,
            CONFIG.endpoint,
        ):
            self.assertNotIn(private, str(page))
        for error, principal in ((rejected, "user"), (denied, "tester")):
            status, page = self.request("/api/audit/query", {"request_id": error["request_id"]})
            self.assertEqual(status, 200)
            rows = page["records"]
            assert isinstance(rows, list)
            self.assertTrue(
                any(
                    r["principal_id"] == principal
                    and r["decision"] == "deny"
                    and r["reason_code"] == "permission_denied"
                    for r in rows
                )
            )
            self.assertTrue(all(r["run_id"] is None and r["session_id"] is None for r in rows))

    def test_admin_pagination_is_stable_while_queries_add_new_audit_events(self) -> None:
        self.request("/api/login", {"account": "admin"})
        for _ in range(13):
            self.assertEqual(self.request("/api/models")[0], 200)
        status, first = self.request("/api/audit/query", {})
        self.assertEqual(status, 200)
        rows = first["records"]
        assert isinstance(rows, list)
        self.assertEqual(len(rows), 20)
        self.assertEqual(first["next_before"], rows[-1]["audit_id"])
        self.assertNotIn(first["request_id"], {r["request_id"] for r in rows})
        status, second = self.request("/api/audit/query", {"before": first["next_before"]})
        self.assertEqual(status, 200)
        more = second["records"]
        assert isinstance(more, list)
        self.assertEqual(len(more), 6)
        self.assertIsNone(second["next_before"])
        self.assertEqual(len({r["audit_id"] for r in rows + more}), 26)
        self.assertEqual(
            self.request("/api/audit/query", {"request_id": "missing"})[1]["records"], []
        )
        self.assertEqual(self.request("/api/audit/query", {"before": "missing"})[0], 404)
        self.assertEqual(self.request("/api/audit/query", {"scope": "elsewhere"})[0], 400)
