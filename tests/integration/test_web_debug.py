from agent_foundry.framework.audit import AuditDecision
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, grant_tester, login
from tests.web_client import WebHttpCase


class WebDebugTest(WebHttpCase):
    retain_messages = True

    def test_only_authorized_drafts_are_visible_and_missing_model_never_runs(self) -> None:
        admin = login(self.app, "admin")
        self.app.create_agent("未授权草稿", admin)
        first = self.app.create_agent("试调助手", admin)
        draft = self.app.save_draft(
            first, {"instructions": "内部指令", "engine": "simulated"}, admin
        )
        grant_tester(self.app, draft.agent_id)
        self.request("/api/login", {"account": "tester"})
        status, catalog = self.request("/api/agents/debuggable")
        self.assertEqual(status, 200)
        self.assertEqual(
            catalog["agents"],
            [{"agent_id": draft.agent_id, "name": "试调助手", "versions": [1, 2]}],
        )
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        body = {"agent_id": draft.agent_id, "message": "你好"}
        for version, hint in ((1, "指令"), (2, "模型服务")):
            status, error = self.request("/api/agents/debug", {**body, "version": version})
            self.assertEqual(status, 409)
            self.assertIn(hint, str(error["error"]))
            self.assertNotIn("run_id", error)
        self.assertEqual(engine.call_count, 0)
        self.assertEqual(self.app.history.list_sessions(login(self.app, "tester")).sessions, ())

    def test_debug_uses_selected_version_and_independent_sessions_without_publication(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG, "内部指令")
        self.app.save_draft(draft, {"resources": ()}, login(self.app, "admin"))
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.request("/api/login", {"account": "tester"})
        body = {"agent_id": draft.agent_id, "version": draft.version, "message": "试调"}
        for invalid in ({"message": "   "}, {"version": 0}, {"account": "admin"}):
            self.assertEqual(self.request("/api/agents/debug", {**body, **invalid})[0], 400)
        status, first = self.request("/api/agents/debug", body)
        self.assertEqual(status, 200)
        self.assertEqual((first["status"], first["reply"]), ("COMPLETED", "合成回复"))
        engine.enqueue(SimulationPlan(failure="内部模拟故障"))
        status, failed = self.request("/api/agents/debug", body)
        self.assertEqual(status, 200)
        self.assertEqual((failed["status"], failed["reply"]), ("FAILED", None))
        self.assertTrue(failed["reason"])
        for key in ("request_id", "session_id", "run_id"):
            self.assertNotEqual(first[key], failed[key])
        tester = login(self.app, "tester")
        run = self.app.get_run(str(first["run_id"]), tester)
        self.assertEqual(
            (run.session_id, run.request_id), (first["session_id"], first["request_id"])
        )
        self.assertEqual(self.app.list_agents(tester), ())
        for sensitive in ("内部指令", "内部模拟故障", CONFIG.credential_ref, CONFIG.endpoint):
            self.assertNotIn(sensitive, str((first, failed)))
        self.assertEqual(engine.call_count, 2)

    def test_revocation_and_direct_requests_recheck_current_employee(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        body = {"agent_id": draft.agent_id, "version": draft.version, "message": "你好"}
        self.assertEqual(self.request("/api/agents/debug", body)[0], 401)
        self.request("/api/login", {"account": "tester"})
        self.assertTrue(self.request("/api/agents/debuggable")[1]["agents"])
        tester = login(self.app, "tester")
        self.app.grants.revoke(
            login(self.app, "admin"), draft.agent_id, tester.principal_kind, tester.principal_id
        )
        for account in ("tester", "user", "auditor"):
            if account != "tester":
                self.request("/api/login", {"account": account})
            self.assertEqual(self.request("/api/agents/debuggable")[1]["agents"], [])
            status, error = self.request("/api/agents/debug", body)
            self.assertEqual(status, 403)
            events = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=str(error["request_id"])
            )
            self.assertTrue(any(event.decision == AuditDecision.DENY for event in events))
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 0)


class WebDebugRetentionTest(WebHttpCase):
    def test_metadata_only_storage_refuses_before_execution(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        self.request("/api/login", {"account": "tester"})
        status, error = self.request(
            "/api/agents/debug",
            {
                "agent_id": draft.agent_id,
                "version": draft.version,
                "message": "你好",
            },
        )
        self.assertEqual(status, 409)
        self.assertIn("留存", str(error["error"]))
        self.assertEqual(self.app.history.list_sessions(login(self.app, "tester")).sessions, ())
