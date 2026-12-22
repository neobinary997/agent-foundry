import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import ExternalIdentity, MockIdentitySource
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.authorization import AgentAction
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import (
    FEISHU_TESTER,
    TESTER_BINDINGS,
    WEB_TESTER,
    configure_agent,
    grant_tester,
    login,
)


class EmployeeTests(unittest.IsolatedAsyncioTestCase):
    def test_roles_and_explicit_agent_grants(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend), TemporaryDirectory() as root:
                path = Path(root) / "test.sqlite" if backend == StorageBackend.SQLITE else None
                source = MockIdentitySource(bindings=TESTER_BINDINGS)
                with closing(start(backend, sqlite_path=path, identity_source=source)) as app:
                    admin, developer, tester, user, auditor = (
                        login(app, name)
                        for name in ("admin", "developer", "tester", "user", "auditor")
                    )
                    app.resources.save_provider(admin, "model", "模型", CONFIG)
                    draft = app.create_agent("报告助手", developer)
                    draft = app.save_draft(
                        draft,
                        {
                            "engine": "simulated",
                            "instructions": "整理报告",
                            "resources": (("model", 1),),
                        },
                        developer,
                    )
                    draft = app.save_draft(draft, {"instructions": "总结"}, admin)
                    for actor in (developer, admin):
                        self.assertEqual(app.get_draft_agent(draft, actor).agent_id, draft.agent_id)
                    for actor in (tester, user, auditor):
                        with self.assertRaises(PermissionError):
                            app.create_agent("禁止", actor)
                        with self.assertRaises(PermissionError):
                            app.save_draft(draft, {"instructions": "禁止"}, actor)
                        with self.assertRaises(PermissionError):
                            app.get_draft_agent(draft, actor)
                    for actor in (developer, tester, user, auditor):
                        with self.assertRaises(PermissionError):
                            app.resources.save_provider(actor, "denied", "禁止", CONFIG)
                        with self.assertRaises(PermissionError):
                            app.grants.grant(
                                actor,
                                draft.agent_id,
                                actor.principal_kind,
                                actor.principal_id,
                                frozenset({AgentAction.DEBUG}),
                            )
                    for actor in (tester, user, developer):
                        with self.assertRaises(PermissionError):
                            app.storage.query_audit(actor)
                    self.assertTrue(app.storage.query_audit(admin))
                    self.assertTrue(app.storage.query_audit(auditor))
                    self.assertEqual(app.list_agents(user), ())
                    with self.assertRaisesRegex(LookupError, "无正式版本"):
                        app.get_agent(draft.agent_id, user)
                    callers = (login(app, WEB_TESTER), login(app, FEISHU_TESTER))
                    for caller in callers:
                        with self.assertRaises(PermissionError):
                            app.get_draft_agent(draft, caller)
                    grant_tester(app, draft.agent_id)
                    other = app.create_agent("另一个", admin)
                    with self.assertRaises(PermissionError):
                        app.get_draft_agent(other, tester)
                    for caller in callers:
                        self.assertEqual(
                            app.get_draft_agent(draft, caller).agent_id, draft.agent_id
                        )
                    app.grants.revoke(
                        admin, draft.agent_id, tester.principal_kind, tester.principal_id
                    )
                    for caller in callers:
                        with self.assertRaises(PermissionError):
                            app.get_draft_agent(draft, caller)

    async def test_debug_and_history_permissions_are_independent_for_the_same_employee(
        self,
    ) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
            retain_messages=True,
        )
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        tester = login(app, WEB_TESTER)
        web_entry = app.get_draft_agent(draft, tester)
        first = await web_entry.execute("首轮", tester)
        result = await app.wait(first.id, tester)
        self.assertEqual(result.reply, "合成回复")

        def regrant(action: AgentAction) -> None:
            app.grants.revoke(
                login(app, "admin"), draft.agent_id, tester.principal_kind, tester.principal_id
            )
            app.grants.grant(
                login(app, "admin"),
                draft.agent_id,
                tester.principal_kind,
                tester.principal_id,
                frozenset({action}),
            )

        regrant(AgentAction.DEBUG)
        mobile = login(app, FEISHU_TESTER)
        with self.subTest(operation="events"), self.assertRaises(PermissionError):
            await anext(app.events(first.id, mobile, after_sequence=2))
        with self.subTest(operation="get_run"), self.assertRaises(PermissionError):
            app.get_run(first.id, mobile)
        with self.subTest(operation="wait"), self.assertRaises(PermissionError):
            await app.wait(first.id, mobile)

        mobile_entry = app.get_draft_agent(draft, mobile)
        live = await mobile_entry.execute("新调试", mobile)
        stream = app.events(live.id, tester)
        self.assertEqual((await anext(stream)).kind, "PENDING")
        self.assertEqual((await app.wait(live.id, mobile)).reply, "合成回复")
        self.assertEqual([event.kind async for event in stream][-1], "COMPLETED")

        regrant(AgentAction.READ_OWN_HISTORY)
        with self.assertRaises(PermissionError):
            app.get_draft_agent(draft, tester)
        for entry, identity in ((web_entry, WEB_TESTER), (mobile_entry, FEISHU_TESTER)):
            with self.subTest(channel=identity.channel), self.assertRaises(PermissionError):
                await entry.execute("撤权后调试", login(app, identity))
        self.assertEqual(app.get_run(first.id, tester), result)
        self.assertEqual(await app.wait(first.id, mobile), result)
        replay = app.events(first.id, mobile, after_sequence=2)
        self.assertTrue((await anext(replay)).text)
        regrant(AgentAction.DEBUG)
        with self.assertRaises(PermissionError):
            await anext(replay)

    async def test_admin_uses_own_authority_and_preserves_the_employee_session(self) -> None:
        web_admin = ExternalIdentity("web", "console", "admin")
        feishu_admin = ExternalIdentity("feishu", "test-app", "ou_admin")
        source = MockIdentitySource(
            bindings=[*TESTER_BINDINGS, (web_admin, Account.ADMIN), (feishu_admin, Account.ADMIN)]
        )
        app = start(
            StorageBackend.MEMORY,
            identity_source=source,
            retain_messages=True,
            retain_native_history=True,
        )
        self.addCleanup(app.close)

        admin = login(app, "admin")
        developer = login(app, "developer")
        tester = login(app, WEB_TESTER)
        draft = configure_agent(app, "simulated", CONFIG)
        first = await app.get_draft_agent(draft, tester).execute("首轮", tester)
        mobile = login(app, FEISHU_TESTER)
        self.assertEqual((await app.wait(first.id, mobile)).status, "COMPLETED")
        user = login(app, "user")
        app.grants.grant(
            login(app, "admin"),
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        for other in (developer, user, login(app, "auditor")):
            with self.assertRaises(PermissionError):
                app.get_run(first.id, other)
            with self.assertRaises(PermissionError):
                await app.wait(first.id, other)
            with self.assertRaises(PermissionError):
                await anext(app.events(first.id, other))
            with self.assertRaises(PermissionError):
                app.get_session_agent(first.session_id, other)

        app.grants.revoke(admin, draft.agent_id, tester.principal_kind, tester.principal_id)
        with self.assertRaises(PermissionError):
            app.get_run(first.id, mobile)
        self.assertEqual(app.get_run(first.id, admin).reply, "合成回复")
        self.assertEqual([e.kind async for e in app.events(first.id, admin)][-1], "COMPLETED")
        follow = app.get_session_agent(first.session_id, login(app, web_admin))
        with self.assertRaises(PermissionError):
            await follow.resume(first.session_id, "借用管理员入口", developer)
        with self.assertRaises(PermissionError):
            await follow.resume(
                first.session_id, "失去管理权限", replace(admin, permissions=developer.permissions)
            )
        actor = login(app, feishu_admin)
        second = await follow.resume(first.session_id, "管理员追问", actor)
        self.assertEqual(second.session_id, first.session_id)
        self.assertEqual((await app.wait(second.id, admin)).status, "COMPLETED")
        records = app.storage.query_audit(login(app, "auditor"), request_id=actor.request_id)
        self.assertEqual({e.principal_id for e in records}, {"admin"})
        self.assertEqual(
            {e.action for e in records if e.result == "success"}, {"run.submit", "run.execute"}
        )
        with app.storage.transaction() as tx:
            (session,) = tx.sessions.list_sessions()
            self.assertEqual(session.principal_id, "tester")
        grant_tester(app, draft.agent_id)
        self.assertEqual(app.get_run(second.id, mobile).reply, "合成回复")
        third = await app.get_session_agent(first.session_id, mobile).resume(
            first.session_id, "继续", mobile
        )
        self.assertEqual((await app.wait(third.id, mobile)).status, "COMPLETED")
        for creator in (admin, developer):
            run = await app.get_draft_agent(draft, creator).execute("本人首轮", creator)
            self.assertEqual((await app.wait(run.id, creator)).status, "COMPLETED")
