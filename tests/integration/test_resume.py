import unittest

from agent_foundry.applications import Handler
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable, Request
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class ResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_turns_share_pinned_configuration_and_history_only(self) -> None:
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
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
        user = login(app, "web:tester")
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
        caller = login(app, "feishu:tester")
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
                user = login(app, "web:tester")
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
