import asyncio

from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, grant_tester, login
from tests.web_client import WebHttpCase


class WorkbenchTests(WebHttpCase):
    retain_messages = True
    retain_native_history = True

    def test_recent_runs_show_both_turns_without_text_and_recheck_current_access(self) -> None:
        path = "/api/history/recent"
        self.assertEqual(self.request(path)[0], 401)
        self.request("/api/login", {"account": "admin"})
        self.assertEqual(self.request(path)[1]["runs"], [])
        draft = configure_agent(self.app, "simulated", CONFIG)
        self.request("/api/login", {"account": "tester"})
        status, first = self.request(
            "/api/agents/debug",
            {"agent_id": draft.agent_id, "version": draft.version, "message": "仅详情可读"},
        )
        self.assertEqual(status, 200)
        session_id = str(first["session_id"])

        async def follow_up() -> str:
            turn = await self.app.debug.resume(login(self.app, "tester"), session_id, "追问标记")
            await self.app.debug.wait(login(self.app, "tester"), turn.run_id)
            return turn.run_id

        second_id = asyncio.run(follow_up())
        status, summary = self.request(path)
        self.assertEqual(status, 200)
        runs = summary["runs"]
        assert isinstance(runs, list)
        self.assertEqual([item["run_id"] for item in runs], [second_id, first["run_id"]])
        for item in runs:
            self.assertEqual(item["session_id"], session_id)
            self.assertEqual(item["version"], draft.version)
            self.assertEqual(item["status"], "COMPLETED")
        for private in (
            "仅详情可读",
            "追问标记",
            "合成回复",
            CONFIG.credential_ref,
            CONFIG.endpoint,
        ):
            self.assertNotIn(private, str(summary))

        self.request("/api/login", {"account": "admin"})
        self.assertEqual(self.request(path)[1]["runs"], [])
        self.request("/api/login", {"account": "auditor"})
        self.assertEqual(self.request(path)[0], 403)
        self.assertEqual(self.request("/api/channel-instances")[0], 403)
        self.request("/api/login", {"account": "tester"})
        self.app.grants.change_debug(
            login(self.app, "admin"), draft.agent_id, login(self.app, "tester"), enabled=False
        )
        self.assertEqual(self.request(path)[0], 403)
        self.assertEqual(self.request("/api/history/detail", {"session_id": session_id})[0], 403)
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 2)

    def test_recent_limit_applies_after_revoked_agents_are_removed(self) -> None:
        allowed = configure_agent(self.app, "simulated", CONFIG)
        developer = login(self.app, "developer")
        other = self.app.create_agent("待撤权", developer)
        other = self.app.save_draft(
            other,
            {"instructions": "合成", "engine": "simulated", "resources": (("simulated", 1),)},
            login(self.app, "developer"),
        )
        grant_tester(self.app, other.agent_id)
        self.request("/api/login", {"account": "tester"})
        expected = []
        for draft in [allowed] * 6 + [other]:
            status, result = self.request(
                "/api/agents/debug",
                {"agent_id": draft.agent_id, "version": draft.version, "message": "合成"},
            )
            self.assertEqual(status, 200)
            if draft == allowed:
                expected.append(result["run_id"])
        self.app.grants.change_debug(
            login(self.app, "admin"), other.agent_id, login(self.app, "tester"), enabled=False
        )
        status, summary = self.request("/api/history/recent")
        self.assertEqual(status, 200)
        runs = summary["runs"]
        assert isinstance(runs, list)
        self.assertEqual([r["run_id"] for r in runs], expected[::-1][:5])
        self.assertNotIn(other.agent_id, str(summary))
