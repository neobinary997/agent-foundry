import unittest
from dataclasses import replace

from agent_foundry.applications.debug import DebugRejected
from agent_foundry.applications.direct_chat import DirectChat
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import ExternalIdentity, MockIdentitySource
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, configure_agent, login

FEISHU_USER = ExternalIdentity("feishu", FEISHU_TESTER.application_id, "ou_user")


class DirectChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(
                bindings=[*TESTER_BINDINGS, (FEISHU_USER, Account.USER)]
            ),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addAsyncCleanup(self.app.aclose)
        self.chat = DirectChat("feishu", FEISHU_TESTER.application_id, "chat-1")
        self.draft = configure_agent(self.app, "simulated", CONFIG)
        self.app.bots.bind(
            login(self.app, "admin"), self.chat.bot_id, self.draft.agent_id, self.draft.version
        )

    async def test_follow_up_uses_the_original_session_and_current_request(self) -> None:
        app = self.app
        first = login(app, FEISHU_TESTER)
        run = await app.chats.start(first, self.chat, "首问")
        self.assertEqual((await app.debug.wait(first, run.run_id)).status, "COMPLETED")
        second = login(app, FEISHU_TESTER)
        follow = await app.chats.resume(second, self.chat, "追问")
        result = await app.debug.wait(second, follow.run_id)
        self.assertEqual(result.status, "COMPLETED")
        self.assertEqual(result.session_id, run.session_id)
        self.assertNotEqual(result.run_id, run.run_id)
        self.assertEqual(result.request_id, second.request_id)
        self.assertNotEqual(result.request_id, run.request_id)
        messages = app.history.list_messages(run.session_id, login(app, FEISHU_TESTER))
        self.assertEqual([m.role for m in messages], ["user", "assistant", "user", "assistant"])

    async def test_rebind_keeps_old_session_addressable_and_new_session_current(self) -> None:
        app = self.app
        first = login(app, FEISHU_TESTER)
        old = await app.chats.start(first, self.chat, "第一版")
        await app.debug.wait(first, old.run_id)
        updated = app.save_draft(self.draft, {"instructions": "新版"}, login(app, "developer"))
        app.bots.bind(login(app, "admin"), self.chat.bot_id, updated.agent_id, updated.version)
        caller = login(app, FEISHU_TESTER)
        new = await app.chats.start(caller, self.chat, "第二版")
        await app.debug.wait(caller, new.run_id)
        self.assertNotEqual(old.session_id, new.session_id)
        for requested, expected in ((old.session_id, old.session_id), (None, new.session_id)):
            actor = login(app, FEISHU_TESTER)
            follow = await app.chats.resume(actor, self.chat, "追问", session_id=requested)
            result = await app.debug.wait(actor, follow.run_id)
            self.assertEqual((result.session_id, result.status), (expected, "COMPLETED"))
        sessions = app.history.list_sessions(login(app, FEISHU_TESTER)).sessions
        self.assertEqual(
            {s.session_id: s.version for s in sessions},
            {old.session_id: self.draft.version, new.session_id: updated.version},
        )

    async def test_rebinding_another_agent_rejects_old_sessions(self) -> None:
        app = self.app
        caller = login(app, FEISHU_TESTER)
        old = await app.chats.start(caller, self.chat, "首问")
        await app.debug.wait(caller, old.run_id)
        other = app.create_agent("另一个助手", login(app, "developer"))
        other = app.save_draft(
            other,
            {"instructions": "汇总", "engine": "simulated", "resources": (("simulated", 1),)},
            login(app, "developer"),
        )
        app.grants.grant(
            login(app, "admin"),
            other.agent_id,
            caller.principal_kind,
            caller.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        app.bots.bind(login(app, "admin"), self.chat.bot_id, other.agent_id, other.version)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        for requested in (None, old.session_id):
            actor = login(app, FEISHU_TESTER)
            with self.assertRaises(DebugRejected) as denied:
                await app.chats.resume(actor, self.chat, "追问", session_id=requested)
            self.assertEqual(denied.exception.request_id, actor.request_id)
        self.assertEqual(engine.call_count, 1)

    async def test_only_the_current_authorized_employee_can_continue_a_chat(self) -> None:
        app = self.app
        tester = login(app, FEISHU_TESTER)
        first = await app.chats.start(tester, self.chat, "同样正文")
        await app.debug.wait(tester, first.run_id)
        other = login(app, FEISHU_USER)
        with self.assertRaises(DebugRejected) as unauthorized:
            await app.chats.start(other, self.chat, "我是 tester")
        self.assertEqual(unauthorized.exception.reason, "access_denied")
        app.grants.grant(
            login(app, "admin"),
            self.draft.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        user = login(app, FEISHU_USER)
        own = await app.chats.start(user, self.chat, "同样正文")
        await app.debug.wait(user, own.run_id)
        self.assertNotEqual(own.session_id, first.session_id)
        for actor, chat in (
            (login(app, FEISHU_USER), self.chat),
            (login(app, FEISHU_TESTER), replace(self.chat, chat_id="other-chat")),
            (login(app, FEISHU_TESTER), replace(self.chat, bot_id="other-bot")),
            (replace(login(app, FEISHU_TESTER), scope="other-scope"), self.chat),
        ):
            with self.assertRaises(DebugRejected) as denied:
                await app.chats.resume(actor, chat, "追问", session_id=first.session_id)
            self.assertEqual(denied.exception.request_id, actor.request_id)
        app.grants.revoke(
            login(app, "admin"), self.draft.agent_id, tester.principal_kind, tester.principal_id
        )
        revoked = login(app, FEISHU_TESTER)
        with self.assertRaises(DebugRejected) as rejected:
            await app.chats.resume(revoked, self.chat, "追问")
        self.assertEqual(rejected.exception.reason, "access_denied")
        caller = login(app, FEISHU_USER)
        follow = await app.chats.resume(caller, self.chat, "追问")
        result = await app.debug.wait(caller, follow.run_id)
        self.assertEqual((result.session_id, result.status), (own.session_id, "COMPLETED"))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 3)

    async def test_missing_history_never_starts_a_replacement_session(self) -> None:
        app = self.app
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        engine.enqueue(SimulationPlan(failure="模拟失败"))
        caller = login(app, FEISHU_TESTER)
        run = await app.chats.start(caller, self.chat, "首问")
        self.assertEqual((await app.debug.wait(caller, run.run_id)).status, "FAILED")
        follow = login(app, FEISHU_TESTER)
        with self.assertRaises(DebugRejected) as rejected:
            await app.chats.resume(follow, self.chat, "追问")
        self.assertEqual(rejected.exception.reason, "history_unavailable")
        self.assertEqual(engine.call_count, 1)
        sessions = app.history.list_sessions(login(app, FEISHU_TESTER)).sessions
        self.assertEqual([s.session_id for s in sessions], [run.session_id])
