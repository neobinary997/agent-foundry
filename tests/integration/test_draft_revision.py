import unittest
from dataclasses import replace

from agent_foundry.applications import Handler, HandlerRegistry
from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.agents import DraftConfigurationError
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable, Request
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, WEB_TESTER, configure_agent, login


class DraftRevisionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addCleanup(app.close)
        self.app = app
        self.requests: list[Request] = []
        self.runtime = SimulatedRuntime(observe_request=self.requests.append)
        app.runtimes.register("report", self.runtime)
        app.handlers.register("report-v1", Handler("旧输入：{}".format, "旧核验：{}".format))
        original = app.save_draft(
            configure_agent(app, "report", CONFIG, "按组汇总"),
            {"application_revision": "report-v1"},
            login(app, "developer"),
        )
        self.old = app.get_draft_agent(original, login(app, "tester"))
        self.first = await self.old.execute("材料", login(app, WEB_TESTER))
        result = await app.wait(self.first.id, login(app, "tester"))
        self.assertEqual((result.model, result.reply), ("model-1", "旧核验：合成回复"))

        provider = app.resources.save_provider(
            login(app, "admin"), "report", "新版模型", replace(CONFIG, model="model-2")
        )
        self.updated = app.save_draft(
            original,
            {
                "instructions": "按月汇总",
                "resources": (("report", provider.revision),),
                "application_revision": "report-v2",
            },
            login(app, "developer"),
        )
        app.handlers.register("report-v2", Handler("新输入：{}".format, "新核验：{}".format))

    def app_with_only_handler(self, revision: str) -> Application[object]:
        handlers = HandlerRegistry()
        handlers.register(revision, self.app.handlers.resolve(revision))
        return replace(self.app, handlers=handlers)

    async def test_follow_up_and_new_session_use_their_own_revision_and_history(self) -> None:
        app = self.app
        sid = self.first.session_id
        follow = app.get_session_agent(sid, login(app, FEISHU_TESTER))
        other = login(app, "user")
        app.grants.grant(
            login(app, "admin"),
            self.old.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        with self.assertRaises(PermissionError):
            app.get_session_agent(sid, login(app, "user"))
        with self.assertRaises(PermissionError):
            await follow.resume(sid, "借用会话", login(app, "user"))
        resumed = await follow.resume(sid, "追问", login(app, FEISHU_TESTER))
        old_result = await app.wait(resumed.id, login(app, "tester"))
        self.assertEqual((old_result.model, old_result.reply), ("model-1", "旧核验：合成回复"))

        current = app.get_draft_agent(self.updated, login(app, "tester"))
        fresh = await current.execute("材料", login(app, "tester"))
        new_result = await app.wait(fresh.id, login(app, "tester"))
        self.assertEqual((new_result.model, new_result.reply), ("model-2", "新核验：合成回复"))
        self.assertNotEqual(fresh.session_id, sid)
        self.assertEqual(resumed.session_id, sid)
        self.assertEqual(current.version, self.old.version + 1)
        self.assertNotEqual(current.configuration_fingerprint, self.old.configuration_fingerprint)

        sessions = {
            s.session_id: s for s in app.history.list_sessions(login(app, "tester")).sessions
        }
        self.assertEqual(set(sessions), {sid, fresh.session_id})
        first, second, third = self.requests
        self.assertEqual(len({r.workdir for r in self.requests}), 3)
        self.assertEqual(
            [r.message for r in self.requests], ["旧输入：材料", "旧输入：追问", "新输入：材料"]
        )
        self.assertEqual(
            (self.old.application_revision, current.application_revision),
            ("report-v1", "report-v2"),
        )
        self.assertEqual((self.old.provider_revision, current.provider_revision), (1, 2))
        self.assertEqual(
            [r.instructions for r in self.requests], ["按组汇总", "按组汇总", "按月汇总"]
        )
        self.assertEqual(
            [r.provider.model for r in self.requests], ["model-1", "model-1", "model-2"]
        )
        for session_id, entry, turns in (
            (sid, self.old, (first, second)),
            (fresh.session_id, current, (third,)),
        ):
            session = sessions[session_id]
            self.assertEqual(session.version, entry.version)
            self.assertEqual(session.application_revision, entry.application_revision)
            self.assertEqual(session.configuration_fingerprint, entry.configuration_fingerprint)
            for request in turns:
                self.assertEqual(request.session_id, session_id)
                self.assertEqual(request.agent_revision, str(entry.version))
                self.assertEqual(request.application_revision, entry.application_revision)
                self.assertEqual(request.provider_revision, str(entry.provider_revision))
                self.assertEqual(request.configuration_fingerprint, entry.configuration_fingerprint)
        self.assertTrue(first.native_session_id is None and third.native_session_id is None)
        native = second.native_session_id
        assert native is not None
        self.assertTrue(await self.runtime.has_native_history(sid, native))
        self.assertFalse(await self.runtime.has_native_history(fresh.session_id, native))

    async def test_missing_original_handler_blocks_resume_without_replacing_the_session(
        self,
    ) -> None:
        app = self.app_with_only_handler("report-v2")
        sid = self.first.session_id
        caller = login(app, "tester")
        before = app.history.list_sessions(login(app, "tester"))
        with self.assertRaises(DraftConfigurationError) as error:
            app.get_session_agent(sid, caller)
        self.assertEqual(error.exception.reason, "handler_unavailable")
        logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual(
            [(e.action, e.target_id, e.reason_code) for e in logs if e.result == "failure"],
            [("session.get", sid, "handler_unavailable")],
        )
        self.assertEqual(app.history.list_sessions(login(app, "tester")), before)
        self.assertEqual(self.runtime.call_count, 1)
        self.assertEqual(
            [m.body for m in app.history.list_messages(sid, login(app, "tester"))],
            ["旧输入：材料", "旧核验：合成回复"],
        )
        app.grants.revoke(
            login(app, "admin"), self.old.agent_id, caller.principal_kind, caller.principal_id
        )
        app.grants.grant(
            login(app, "admin"),
            self.old.agent_id,
            caller.principal_kind,
            caller.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        with self.assertRaises(PermissionError):
            app.history.list_messages(sid, login(app, "tester"))
        entry = app.get_draft_agent(self.updated, login(app, "tester"))
        fresh = await entry.execute("新请求", login(app, "tester"))
        self.assertEqual((await app.wait(fresh.id, login(app, "tester"))).reply, "新核验：合成回复")

    async def test_lost_native_history_cannot_fall_back_to_another_session(self) -> None:
        app = self.app
        sid = self.first.session_id
        old_only = self.app_with_only_handler("report-v1")
        with self.assertRaises(DraftConfigurationError) as error:
            old_only.get_draft_agent(self.updated, login(app, "tester"))
        self.assertEqual(error.exception.reason, "handler_unavailable")
        follow = old_only.get_session_agent(sid, login(app, "tester"))
        resumed = await follow.resume(sid, "继续", login(app, "tester"))
        self.assertEqual(
            (await app.wait(resumed.id, login(app, "tester"))).reply, "旧核验：合成回复"
        )
        native = self.requests[-1].native_session_id
        assert native is not None

        current = app.get_draft_agent(self.updated, login(app, "tester"))
        fresh = await current.execute("新材料", login(app, "tester"))
        await app.wait(fresh.id, login(app, "tester"))
        sessions = app.history.list_sessions(login(app, "tester"))
        messages = app.history.list_messages(sid, login(app, "tester"))
        self.runtime.set_native_history(sid, native, available=False)
        caller = login(app, "tester")
        with self.assertRaises(NativeHistoryUnavailable):
            await app.get_session_agent(sid, caller).resume(sid, "原生历史已丢失", caller)
        self.assertEqual(self.runtime.call_count, 3)
        self.assertEqual(app.history.list_sessions(login(app, "tester")), sessions)
        self.assertEqual(app.history.list_messages(sid, login(app, "tester")), messages)
        self.assertEqual(
            app.history.list_events(resumed.id, login(app, "tester"))[-1].kind, "COMPLETED"
        )
        new_follow = app.get_session_agent(fresh.session_id, login(app, "tester"))
        again = await new_follow.resume(fresh.session_id, "继续", login(app, "tester"))
        self.assertEqual((await app.wait(again.id, login(app, "tester"))).reply, "新核验：合成回复")
        new_native = self.requests[-1].native_session_id
        assert new_native is not None
        self.assertFalse(new_native == native)
        self.assertFalse(await self.runtime.has_native_history(sid, new_native))
