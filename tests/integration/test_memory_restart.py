import unittest
from contextlib import aclosing

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, grant_tester, login


class MemoryRestartTests(unittest.IsolatedAsyncioTestCase):
    async def test_restart_discards_agents_sessions_and_grants(self) -> None:
        def open_app() -> Application[object]:
            return start(
                StorageBackend.MEMORY,
                identity_source=MockIdentitySource(),
                retain_messages=True,
                retain_native_history=True,
            )

        async with aclosing(open_app()) as first:
            engine = first.runtimes.resolve("simulated")
            assert isinstance(engine, SimulatedRuntime)
            engine.enqueue(SimulationPlan(reply="20 件"))
            engine.enqueue(SimulationPlan(reply="8 件"))
            draft = configure_agent(first, "simulated", CONFIG)
            entry = first.get_draft_agent(draft, login(first, "tester"))
            turn = await entry.execute("一组 12 件，二组 8 件。合计多少？", login(first, "tester"))
            self.assertEqual((await first.wait(turn.id, login(first, "tester"))).reply, "20 件")
            follow = first.get_session_agent(turn.session_id, login(first, "tester"))
            reply = await follow.resume(turn.session_id, "二组多少？", login(first, "tester"))
            self.assertEqual((await first.wait(reply.id, login(first, "tester"))).reply, "8 件")
            self.assertIsNotNone(first.grants.current_grant(login(first, "tester"), draft.agent_id))
            visible = first.history.list_sessions(
                login(first, "admin"), principal_id=login(first, "tester").principal_id
            ).sessions
            self.assertIn(turn.session_id, [session.session_id for session in visible])
            first.get_draft_agent(draft, login(first, "admin"))

        async with aclosing(open_app()) as second:
            admin = login(second, "admin")
            self.assertIsNone(second.grants.current_grant(login(second, "tester"), draft.agent_id))
            self.assertEqual(
                second.history.list_sessions(
                    admin, principal_id=login(second, "tester").principal_id
                ).sessions,
                (),
            )
            with self.assertRaisesRegex(LookupError, "Agent 不存在"):
                second.get_draft_agent(draft, admin)
            second.resources.save_provider(admin, "simulated", "simulated", CONFIG)
            new = second.create_agent("报告助手", login(second, "developer"))
            self.assertNotEqual(new.agent_id, draft.agent_id)
            new = second.save_draft(
                new,
                {
                    "instructions": "汇总报告",
                    "engine": "simulated",
                    "resources": (("simulated", 1),),
                },
                login(second, "developer"),
            )
            with self.assertRaises(PermissionError):
                second.get_draft_agent(new, login(second, "tester"))
            grant_tester(second, new.agent_id)
            entry = second.get_draft_agent(new, login(second, "tester"))
            run = await entry.execute("新材料", login(second, "tester"))
            self.assertEqual(
                (await second.wait(run.id, login(second, "tester"))).status, "COMPLETED"
            )
