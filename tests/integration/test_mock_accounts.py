import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.authorization import AgentAction
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, grant_tester, login


class EmployeeTests(unittest.IsolatedAsyncioTestCase):
    def test_roles_and_explicit_agent_grants(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend), TemporaryDirectory() as root:
                path = Path(root) / "test.sqlite" if backend == StorageBackend.SQLITE else None
                source = MockIdentitySource()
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
                    grant_tester(app, draft.agent_id)
                    other = app.create_agent("另一个", admin)
                    with self.assertRaises(PermissionError):
                        app.get_draft_agent(other, tester)
                    mobile = login(app, "feishu:tester")
                    self.assertEqual(app.get_draft_agent(draft, mobile).agent_id, draft.agent_id)
                    app.grants.revoke(
                        admin, draft.agent_id, tester.principal_kind, tester.principal_id
                    )
                    with self.assertRaises(PermissionError):
                        app.get_draft_agent(draft, mobile)

    async def test_admin_uses_own_authority_and_preserves_the_employee_session(self) -> None:
        source = MockIdentitySource()
        app = start(
            StorageBackend.MEMORY,
            identity_source=source,
            retain_messages=True,
            retain_native_history=True,
        )
        self.addCleanup(app.close)

        admin = login(app, "admin")
        developer = login(app, "developer")
        tester = login(app, "web:tester")
        draft = configure_agent(app, "simulated", CONFIG)
        first = await app.get_draft_agent(draft, tester).execute("首轮", tester)
        mobile = login(app, "feishu:tester")
        self.assertEqual((await app.wait(first.id, mobile)).status, "COMPLETED")
        for other in (developer, login(app, "user"), login(app, "auditor")):
            with self.assertRaises(PermissionError):
                app.get_run(first.id, other)
            with self.assertRaises(PermissionError):
                app.get_session_agent(first.session_id, other)

        app.grants.revoke(admin, draft.agent_id, tester.principal_kind, tester.principal_id)
        with self.assertRaises(PermissionError):
            app.get_run(first.id, mobile)
        self.assertEqual(app.get_run(first.id, admin).reply, "合成回复")
        self.assertEqual([e.kind async for e in app.events(first.id, admin)][-1], "COMPLETED")
        follow = app.get_session_agent(first.session_id, login(app, "web:admin"))
        with self.assertRaises(PermissionError):
            await follow.resume(first.session_id, "借用管理员入口", developer)
        with self.assertRaises(PermissionError):
            await follow.resume(
                first.session_id, "失去管理权限", replace(admin, permissions=developer.permissions)
            )
        actor = login(app, "feishu:admin")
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
