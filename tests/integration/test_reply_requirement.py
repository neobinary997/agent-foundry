import unittest

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.agents import DraftConfigurationError
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class ReplyRequirementTests(unittest.IsolatedAsyncioTestCase):
    async def test_retention_allows_a_required_reply_on_both_turns(self) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        first = await entry.execute("首问", login(app, "tester"), require_reply=True)
        self.assertEqual((await app.wait(first.id, login(app, "tester"))).reply, "合成回复")
        follow = app.get_session_agent(first.session_id, login(app, "tester"))
        second = await follow.resume(
            first.session_id, "追问", login(app, "tester"), require_reply=True
        )
        self.assertEqual((await app.wait(second.id, login(app, "tester"))).reply, "合成回复")

    async def test_required_reply_is_refused_before_creating_a_session(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        caller = login(app, "tester")
        with self.assertRaisesRegex(DraftConfigurationError, "正文"):
            await entry.execute("禁留首问", caller, require_reply=True)

        audit = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual(
            [(e.action, e.reason_code) for e in audit if e.result == "failure"],
            [("run.submit", "reply_unavailable")],
        )
        self.assertNotIn("禁留首问", repr(audit))
        self.assertEqual(app.history.list_sessions(login(app, "tester")).sessions, ())
        with app.storage.transaction() as tx:
            self.assertEqual(tx.runs.list_runs(), ())
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 0)
        first = await entry.execute("只取元数据", login(app, "tester"))
        result = await app.wait(first.id, login(app, "tester"))
        self.assertEqual((result.status, result.reply), ("COMPLETED", None))

    async def test_refused_reply_leaves_the_original_session_available(self) -> None:
        app = start(
            StorageBackend.MEMORY, identity_source=MockIdentitySource(), retain_native_history=True
        )
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        first = await entry.execute("首问", login(app, "tester"))
        await app.wait(first.id, login(app, "tester"))
        sid = first.session_id
        follow = app.get_session_agent(sid, login(app, "tester"))
        caller = login(app, "tester")
        with self.assertRaisesRegex(DraftConfigurationError, "正文"):
            await follow.resume(sid, "禁留追问", caller, require_reply=True)

        audit = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual([e.reason_code for e in audit if e.result], ["reply_unavailable"])
        self.assertNotIn("禁留追问", repr(audit))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 1)
        with app.storage.transaction() as tx:
            self.assertEqual([run.run_id for run in tx.runs.list_runs()], [first.id])
        second = await follow.resume(sid, "只取元数据", login(app, "tester"))
        result = await app.wait(second.id, login(app, "tester"))
        self.assertEqual((second.session_id, result.status, result.reply), (sid, "COMPLETED", None))
