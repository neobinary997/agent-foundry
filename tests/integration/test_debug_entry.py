import unittest

from agent_foundry.applications.debug import DebugRejected
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import (
    FEISHU_TESTER,
    TESTER_BINDINGS,
    WEB_TESTER,
    configure_agent,
    grant_tester,
    login,
)


class DebugEntryTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_turns_share_session_but_not_requests(self) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        user = login(app, WEB_TESTER)
        first = await app.debug.submit(
            user, draft.agent_id, draft.version, "首问", require_reply=True
        )
        result = await app.debug.wait(user, first.run_id)
        self.assertEqual((result.status, result.reply), ("COMPLETED", "合成回复"))
        caller = login(app, FEISHU_TESTER)
        second = await app.debug.resume(caller, first.session_id, "追问", require_reply=True)
        self.assertEqual(second.session_id, first.session_id)
        self.assertNotEqual(second.run_id, first.run_id)
        self.assertNotEqual(second.request_id, first.request_id)
        self.assertEqual(second.request_id, caller.request_id)
        result = await app.debug.wait(login(app, FEISHU_TESTER), second.run_id)
        self.assertEqual(
            (result.request_id, result.session_id, result.run_id),
            (second.request_id, first.session_id, second.run_id),
        )
        self.assertEqual((result.status, result.reply), ("COMPLETED", "合成回复"))
        app.grants.revoke(
            login(app, "admin"), draft.agent_id, caller.principal_kind, caller.principal_id
        )
        revoked = login(app, FEISHU_TESTER)
        with self.assertRaises(DebugRejected) as caught:
            await app.debug.resume(revoked, first.session_id, "撤权后追问")
        self.assertEqual(
            (caught.exception.request_id, caught.exception.reason),
            (revoked.request_id, "access_denied"),
        )
        with self.assertRaises(DebugRejected):
            await app.debug.wait(revoked, second.run_id)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 2)

    async def test_failed_terminal_does_not_expose_engine_message(self) -> None:
        app = start(
            StorageBackend.MEMORY, identity_source=MockIdentitySource(), retain_messages=True
        )
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        engine.enqueue(SimulationPlan(failure="模拟失败"))
        user = login(app, "tester")
        run = await app.debug.submit(
            user, draft.agent_id, draft.version, "首问", require_reply=True
        )
        result = await app.debug.wait(user, run.run_id)
        self.assertEqual(
            (result.status, result.reason, result.reply), ("FAILED", "engine_failure", None)
        )
        self.assertNotIn("模拟失败", repr(result))

    async def test_missing_configuration_rejected_before_submission(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addAsyncCleanup(app.aclose)
        draft = app.create_agent("空草稿", login(app, "developer"))
        grant_tester(app, draft.agent_id)
        user = login(app, "tester")
        with self.assertRaises(DebugRejected) as caught:
            await app.debug.submit(user, draft.agent_id, draft.version, "首问")
        self.assertEqual(caught.exception.reason, "missing_instructions")
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 0)
        self.assertEqual(caught.exception.request_id, user.request_id)
        self.assertEqual(app.history.list_sessions(user).sessions, ())

    async def test_reply_requires_retention(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addAsyncCleanup(app.aclose)
        draft = configure_agent(app, "simulated", CONFIG)
        user = login(app, "tester")
        with self.assertRaises(DebugRejected) as caught:
            await app.debug.submit(user, draft.agent_id, draft.version, "首问", require_reply=True)
        self.assertEqual(caught.exception.request_id, user.request_id)
        self.assertEqual(caught.exception.reason, "reply_unavailable")
        self.assertEqual(app.history.list_sessions(user).sessions, ())

        user = login(app, "tester")
        first = await app.debug.submit(user, draft.agent_id, draft.version, "仅元数据")
        result = await app.debug.wait(user, first.run_id)
        self.assertEqual((result.status, result.reply), ("COMPLETED", None))
        caller = login(app, "tester")
        with self.assertRaises(DebugRejected) as failed:
            await app.debug.resume(caller, first.session_id, "追问")
        self.assertEqual(
            (failed.exception.request_id, failed.exception.reason),
            (caller.request_id, "history_unavailable"),
        )
        sessions = app.history.list_sessions(caller).sessions
        self.assertEqual([s.session_id for s in sessions], [first.session_id])
