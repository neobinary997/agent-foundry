import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.authorization import AgentAction, PrincipalKind
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG
from tests.contracts.submission_contract import configure
from tests.mock_accounts import configure_agent, login


class ExecuteTests(unittest.IsolatedAsyncioTestCase):
    async def test_awaiting_first_turn_commits_an_occupied_debug_session(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        user = login(app, "tester")
        first = await entry.execute("报告正文", user)
        with app.storage.transaction() as tx:
            (session,) = tx.sessions.list_sessions()
            (run,) = tx.runs.list_runs()
            (event,) = tx.runs.list_events()
            self.assertFalse(tx.sessions.list_messages())
        self.assertEqual((session.session_id, session.active_run_id), (first.session_id, first.id))
        self.assertEqual((session.agent_id, session.version), (draft.agent_id, draft.version))
        self.assertEqual(session.configuration_fingerprint, entry.configuration_fingerprint)
        self.assertEqual(session.application_revision, "generic-v1")
        self.assertEqual(session.purpose, "debug")
        self.assertEqual(session.initial_tools, frozenset())
        self.assertIsNone(session.experiment_id)
        self.assertIsNone(session.release_seq)
        self.assertEqual((run.run_id, run.session_id), (first.id, first.session_id))
        self.assertEqual((run.status, run.request_id), ("PENDING", user.request_id))
        self.assertEqual((event.run_id, event.sequence, event.kind), (first.id, 1, "PENDING"))
        decision, result = app.storage.query_audit(
            login(app, "auditor"), request_id=user.request_id
        )
        self.assertEqual((decision.action, decision.decision), ("run.submit", "allow"))
        self.assertEqual(
            (result.result, result.session_id, result.run_id),
            ("success", first.session_id, first.id),
        )
        self.assertNotIn("报告正文", repr((session, run, event, decision, result)))
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 0)

    async def test_entry_cannot_be_transferred_retargeted_or_used_after_revocation(self) -> None:
        app = start(StorageBackend.MEMORY)
        self.addCleanup(app.close)
        draft = configure(app)
        user = context("debug")
        entry = app.get_draft_agent(draft, user)
        for caller in (
            replace(context("debug"), principal_id="other"),
            replace(context("debug"), principal_kind=PrincipalKind.SERVICE),
            context("debug", "team-b"),
        ):
            app.grants.grant(
                context("grant.manage", caller.scope),
                draft.agent_id,
                caller.principal_kind,
                caller.principal_id,
                frozenset({AgentAction.DEBUG}),
            )
            with self.assertRaises(PermissionError):
                await entry.execute("测试", caller)
            (denial,) = app.storage.query_audit(
                context("audit.read", caller.scope), request_id=caller.request_id
            )
            self.assertEqual(
                (denial.action, denial.decision, denial.reason_code),
                ("run.submit", "deny", "permission_denied"),
            )
        app.grants.revoke(
            context("grant.manage"), draft.agent_id, user.principal_kind, user.principal_id
        )
        with self.assertRaises(PermissionError):
            await entry.execute("测试", context("debug"))
        app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        with self.assertRaises(ValueError):
            await replace(entry, configuration_fingerprint="changed").execute("测试", user)
        first = await entry.execute("测试", context("debug"))
        with app.storage.transaction() as tx:
            self.assertEqual([run.run_id for run in tx.runs.list_runs()], [first.id])

    async def test_subjects_and_turns_have_independent_workspaces_until_close(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        user = login(app, "tester")
        other = login(app, "user")
        app.grants.grant(
            login(app, "admin"),
            draft.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        self.assertFalse(hasattr(app, "pending"))
        environments = []
        runtime_ids = set()
        for actor in (user, other, user):
            handle = await app.get_draft_agent(draft, actor).execute("合成材料", actor)
            pending = app._pending._items[handle.id]
            environment = pending.environment
            runtime_ids.add(id(pending.runtime))
            self.assertIsNot(pending.runtime, app.runtimes.resolve("simulated"))
            self.assertEqual(pending.request.workdir, environment.workdir)
            self.assertEqual(environment.owner.principal_id, actor.principal_id)
            self.assertEqual(environment.session_id, handle.session_id)
            self.assertTrue(environment.workdir.is_dir())
            self.assertFalse((environment.workdir / "marker").exists())
            (environment.workdir / "marker").write_text(actor.principal_id)
            environments.append(environment)
        self.assertEqual(len({item.workdir for item in environments}), 3)
        self.assertEqual(len(runtime_ids), 3)
        app.close()
        self.assertTrue(all(not item.workdir.exists() for item in environments))

    def test_invalid_startup_policy_rejected(self) -> None:
        import json

        for bad in ("0", "-1", "false", "true", "1.5"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                start(
                    StorageBackend.MEMORY,
                    identity_source=MockIdentitySource(),
                    pending_capacity=json.loads(bad),
                ).close()
        for bad in ('"false"', "1"):
            with self.assertRaises(ValueError):
                start(
                    StorageBackend.MEMORY,
                    identity_source=MockIdentitySource(),
                    retain_messages=json.loads(bad),
                ).close()

    async def test_sqlite_rejects_submission_without_fallback(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "pending.sqlite"
        app = start(StorageBackend.SQLITE, sqlite_path=path, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        entry = app.get_draft_agent(configure_agent(app, "simulated", CONFIG), login(app, "tester"))
        user = login(app, "tester")
        with self.assertRaisesRegex(NotImplementedError, "SQLite"):
            await entry.execute("材料", user)
        decision, failure = app.storage.query_audit(
            login(app, "auditor"), request_id=user.request_id
        )
        self.assertEqual((decision.decision, failure.result), ("allow", "failure"))
        self.assertIsNone(failure.run_id)
        runtime = app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        self.assertEqual(runtime.call_count, 0)
