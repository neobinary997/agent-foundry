import unittest
from contextlib import aclosing
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.applications import Handler
from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable, Request
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, WEB_TESTER, configure_agent, login


class ResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_advanced_history_cannot_be_resumed(self) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addAsyncCleanup(app.aclose)
        native_turns: dict[str, list[str]] = {}

        def advance_history(request: Request) -> None:
            # 模拟引擎在返回错误之前已将追问写入原生历史。
            if request.native_session_id is not None:
                native_turns.setdefault(request.native_session_id, []).append(request.message)

        engine = SimulatedRuntime(observe_request=advance_history)
        app.runtimes.register("report", engine)
        other = app.runtimes.resolve("simulated")
        assert isinstance(other, SimulatedRuntime)
        user = login(app, "tester")
        first = await app.get_draft_agent(configure_agent(app, "report", CONFIG), user).execute(
            "首问", user
        )
        self.assertEqual((await app.wait(first.id, user)).status, "COMPLETED")
        follow = app.get_session_agent(first.session_id, user)
        engine.enqueue(SimulationPlan(failure="推进后失败"))
        failed = await follow.resume(first.session_id, "失败追问", user)
        self.assertEqual((await app.wait(failed.id, user)).status, "FAILED")
        (native,) = native_turns
        self.assertEqual(native_turns[native], ["失败追问"])
        self.assertTrue(await engine.has_native_history(first.session_id, native))
        with self.assertRaises(NativeHistoryUnavailable):
            await follow.resume(first.session_id, "再次追问", login(app, "tester"))
        with self.assertRaises(NativeHistoryUnavailable):
            app.get_session_agent(first.session_id, login(app, "tester"))
        self.assertEqual((engine.call_count, other.call_count), (2, 0))
        self.assertEqual(len(app.history.list_sessions(user).sessions), 1)
        self.assertEqual(app.get_run(first.id, user).status, "COMPLETED")
        self.assertEqual(app.get_run(failed.id, user).status, "FAILED")
        self.assertEqual(
            [m.body for m in app.history.list_messages(first.session_id, user)],
            ["首问", "合成回复", "失败追问"],
        )
        self.assertEqual(app.history.list_events(failed.id, user)[-1].kind, "FAILED")

    async def test_sqlite_reopen_keeps_history_and_requires_the_original_native_session(
        self,
    ) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "resume.sqlite"
        requests: list[Request] = []

        def open_app(engine: SimulatedRuntime) -> Application[object]:
            app = start(
                StorageBackend.SQLITE,
                sqlite_path=path,
                identity_source=MockIdentitySource(),
                retain_messages=True,
                retain_native_history=True,
            )
            app.runtimes.register("report", engine)
            return app

        engine = SimulatedRuntime(observe_request=requests.append)
        engine.enqueue(SimulationPlan(chunks=("20", "件"), reply="20 件"))
        engine.enqueue(SimulationPlan(chunks=("8", "件"), reply="8 件"))
        async with aclosing(open_app(engine)) as app:
            draft = configure_agent(app, "report", CONFIG)
            entry = app.get_draft_agent(draft, login(app, "tester"))
            question = "一组 12 件，二组 8 件。合计多少？"
            first = await entry.execute(question, login(app, "tester"))
            sid = first.session_id
            total = await app.wait(first.id, login(app, "tester"))
            follow = app.get_session_agent(sid, login(app, "tester"))
            second = await follow.resume(sid, "二组多少？", login(app, "tester"))
            answer = await app.wait(second.id, login(app, "tester"))
            self.assertEqual(second.session_id, sid)
            self.assertNotEqual(first.id, second.id)
            self.assertEqual((total.status, total.reply), ("COMPLETED", "20 件"))
            self.assertEqual((answer.status, answer.reply), ("COMPLETED", "8 件"))
            (session,) = app.history.list_sessions(login(app, "tester")).sessions
            self.assertEqual((session.session_id, session.principal_id), (sid, "tester"))
            messages = app.history.list_messages(sid, login(app, "tester"))
            self.assertEqual(
                [(m.sequence, m.role, m.run_id, m.body) for m in messages],
                [
                    (1, "user", first.id, question),
                    (2, "assistant", first.id, "20 件"),
                    (3, "user", second.id, "二组多少？"),
                    (4, "assistant", second.id, "8 件"),
                ],
            )
            events = {
                run.id: app.history.list_events(run.id, login(app, "tester"))
                for run in (first, second)
            }
            for stream in events.values():
                self.assertEqual([e.sequence for e in stream], [1, 2, 3, 4, 5])
                self.assertEqual(
                    [e.kind for e in stream], ["PENDING", "RUNNING", "DELTA", "DELTA", "COMPLETED"]
                )
            native = requests[1].native_session_id
            assert native is not None

        restored = SimulatedRuntime(observe_request=requests.append)
        async with aclosing(open_app(restored)) as reopened:
            follow = reopened.get_session_agent(sid, login(reopened, "tester"))
            caller = login(reopened, "tester")
            with self.assertRaises(NativeHistoryUnavailable):
                await follow.resume(sid, "一组多少？", caller)
            self.assertEqual(restored.call_count, 0)
            logs = reopened.storage.query_audit(
                login(reopened, "auditor"), request_id=caller.request_id
            )
            self.assertEqual([e.reason_code for e in logs if e.result], ["history_unavailable"])
            self.assertEqual(
                reopened.history.list_sessions(login(reopened, "tester")).sessions, (session,)
            )
            with reopened.storage.transaction() as tx:
                self.assertEqual([r.run_id for r in tx.runs.list_runs()], [first.id, second.id])
            page = reopened.history.list_messages(sid, login(reopened, "tester"), limit=2)
            tail = reopened.history.list_messages(
                sid, login(reopened, "tester"), after_sequence=page[-1].sequence, limit=2
            )
            self.assertEqual(page + tail, messages)
            for run in (total, answer):
                self.assertEqual(reopened.get_run(run.run_id, login(reopened, "tester")), run)
                self.assertEqual(
                    reopened.history.list_events(run.run_id, login(reopened, "tester")),
                    events[run.run_id],
                )

            # 模拟引擎重新提供原生历史，标识取自重开前的引擎请求。
            restored.set_native_history(sid, native, True)
            restored.enqueue(SimulationPlan(reply="12 件"))
            third = await follow.resume(sid, "一组多少？", login(reopened, "tester"))
            result = await reopened.wait(third.id, login(reopened, "tester"))
            self.assertEqual(
                (third.session_id, result.status, result.reply), (sid, "COMPLETED", "12 件")
            )
            self.assertEqual(requests[-1].native_session_id, native)
            self.assertEqual(
                requests[-1].configuration_fingerprint, entry.configuration_fingerprint
            )
            self.assertEqual(
                [
                    m.body
                    for m in reopened.history.list_messages(
                        sid, login(reopened, "tester"), after_sequence=4
                    )
                ],
                ["一组多少？", "12 件"],
            )

    async def test_two_turns_share_pinned_configuration_and_history_only(self) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
            retain_messages=True,
            retain_native_history=True,
            pending_capacity=1,
        )
        self.addCleanup(app.close)
        requests: list[Request] = []
        runtime = SimulatedRuntime(observe_request=requests.append)
        runtime.enqueue(SimulationPlan(reply="材料已整理"))
        runtime.enqueue(SimulationPlan(reply="来自附录"))
        app.runtimes.register("report", runtime)
        app.handlers.register("report-v1", Handler("整理{}".format, "核验{}".format))
        user = login(app, WEB_TESTER)
        draft = app.save_draft(
            configure_agent(app, "simulated", CONFIG),
            {"engine": "report", "application_revision": "report-v1"},
            login(app, "developer"),
        )
        entry = app.get_draft_agent(draft, user)
        first = await entry.execute("材料", user)
        self.assertEqual((await app.wait(first.id, user)).reply, "核验材料已整理")
        with app.storage.transaction() as tx:
            original = tx.sessions.get_recovery_mapping(first.session_id)
            assert original is not None
        app.save_draft(
            draft,
            {"instructions": "新指令", "application_revision": "generic-v1"},
            login(app, "developer"),
        )
        follow = app.get_session_agent(first.session_id, user)
        self.assertEqual(follow.configuration_fingerprint, entry.configuration_fingerprint)
        caller = login(app, FEISHU_TESTER)
        second = await follow.resume(first.session_id, "依据", caller)
        self.assertEqual(second.session_id, first.session_id)
        self.assertNotEqual(first.id, second.id)
        result = await app.wait(second.id, caller)
        self.assertEqual(app.get_run(second.id, caller), result)
        self.assertEqual((result.status, result.reply), ("COMPLETED", "核验来自附录"))
        before, after = requests
        self.assertNotEqual(before.workdir, after.workdir)
        self.assertEqual(after.instructions, "汇总报告")
        self.assertEqual(after.configuration_fingerprint, before.configuration_fingerprint)
        self.assertIsNone(before.native_session_id)
        self.assertEqual(after.native_session_id, original.native_session_id)
        with app.storage.transaction() as tx:
            (session,) = tx.sessions.list_sessions()
            self.assertEqual((session.version, session.purpose), (draft.version, "debug"))
            self.assertIsNone(session.active_run_id)
            self.assertEqual(
                [(r.run_id, r.request_id, r.status) for r in tx.runs.list_runs()],
                [
                    (first.id, user.request_id, "COMPLETED"),
                    (second.id, caller.request_id, "COMPLETED"),
                ],
            )
            self.assertEqual(
                [(m.run_id, m.sequence, m.role, m.body) for m in tx.sessions.list_messages()],
                [
                    (first.id, 1, "user", "整理材料"),
                    (first.id, 2, "assistant", "核验材料已整理"),
                    (second.id, 3, "user", "整理依据"),
                    (second.id, 4, "assistant", "核验来自附录"),
                ],
            )
            mapping = tx.sessions.get_recovery_mapping(first.session_id)
            assert mapping is not None
            self.assertEqual(mapping.history_ref, second.id)
            self.assertEqual(mapping.native_session_id, original.native_session_id)
        self.assertNotIn(
            original.native_session_id,
            repr(
                (follow, second, result, requests, app.storage.query_audit(login(app, "auditor")))
            ),
        )

    async def test_only_explicit_native_history_retention_allows_continuation(self) -> None:
        for history in (False, True):
            with self.subTest(history=history):
                app = start(
                    StorageBackend.MEMORY,
                    identity_source=MockIdentitySource(),
                    retain_native_history=history,
                )
                self.addCleanup(app.close)
                user = login(app, "tester")
                first = await app.get_draft_agent(
                    configure_agent(app, "simulated", CONFIG), user
                ).execute("材料", user)
                self.assertIsNone((await app.wait(first.id, user)).reply)
                if history:
                    entry = app.get_session_agent(first.session_id, user)
                    second = await entry.resume(first.session_id, "追问", user)
                    result = await app.wait(second.id, user)
                    self.assertEqual((result.status, result.reply), ("COMPLETED", None))
                else:
                    with self.assertRaises(NativeHistoryUnavailable):
                        app.get_session_agent(first.session_id, user)
                with app.storage.transaction() as tx:
                    self.assertEqual(tx.sessions.list_messages(), ())
                    self.assertEqual(len(tx.runs.list_runs()), 2 if history else 1)
