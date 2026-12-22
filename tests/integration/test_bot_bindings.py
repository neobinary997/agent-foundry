import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class BotBindingTests(unittest.TestCase):
    def _start(self, backend: StorageBackend) -> Application[object]:
        path = None
        if backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "bots.sqlite"
        app = start(backend, sqlite_path=path, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        return app

    def test_sqlite_reopen_resolves_the_selected_revision(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "bots.sqlite"
        source = MockIdentitySource()
        with closing(start(StorageBackend.SQLITE, sqlite_path=path, identity_source=source)) as app:
            first = app.create_agent("报告助手", login(app, "developer"))
            app.bots.bind(login(app, "admin"), "bot-a", first.agent_id, first.version)
            app.save_draft(first, {"instructions": "更新指令"}, login(app, "developer"))

        with closing(
            start(StorageBackend.SQLITE, sqlite_path=path, identity_source=source)
        ) as reopened:
            target = reopened.bots.resolve(login(reopened, "admin"), "bot-a")
            self.assertEqual((target.agent_id, target.version), (first.agent_id, first.version))

    def test_rejected_changes_preserve_binding_and_audit_actor(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self._start(backend)
                first = app.create_agent("报告助手", login(app, "developer"))
                other = app.create_agent("另一个助手", login(app, "developer"))
                admin = login(app, "admin")
                app.bots.bind(admin, "bot-a", first.agent_id, first.version)
                denied = login(app, "developer")
                with self.assertRaises(PermissionError):
                    app.bots.bind(denied, "bot-a", other.agent_id, other.version)
                missing = login(app, "admin")
                with self.assertRaises(LookupError):
                    app.bots.bind(missing, "bot-a", first.agent_id, first.version + 1)
                target = app.bots.resolve(login(app, "admin"), "bot-a")
                self.assertEqual((target.agent_id, target.version), (first.agent_id, first.version))
                auditor = login(app, "auditor")
                for actor, result, reason in (
                    (admin, "success", None),
                    (denied, "deny", "permission_denied"),
                    (missing, "failure", "not_found"),
                ):
                    events = app.storage.query_audit(auditor, request_id=actor.request_id)
                    event = events[-1]
                    self.assertEqual(event.action, "bot.bind")
                    self.assertEqual(event.principal_id, actor.principal_id)
                    self.assertEqual(event.result or event.decision, result)
                    self.assertEqual(event.reason_code, reason)

    def test_rebinding_preserves_old_revision_without_grant_publish_or_inference(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self._start(backend)
                first = configure_agent(app, "simulated", CONFIG)
                app.bots.bind(login(app, "admin"), "bot-a", first.agent_id, first.version)
                second = app.save_draft(first, {"instructions": "改版"}, login(app, "developer"))
                tester = login(app, "tester")
                self.assertEqual(app.bots.resolve(tester, "bot-a").version, first.version)
                app.bots.bind(login(app, "admin"), "bot-a", second.agent_id, second.version)
                self.assertEqual(app.bots.resolve(tester, "bot-a").version, second.version)
                self.assertEqual(app.get_draft_agent(first, tester).version, first.version)
                employee = login(app, "user")
                self.assertIsNone(app.grants.current_grant(employee, first.agent_id))
                self.assertEqual(app.list_agents(employee), ())
                for bot_id in ("bot-a", "unknown-bot"):
                    caller = login(app, "user")
                    with self.assertRaises(PermissionError):
                        app.bots.resolve(caller, bot_id)
                    (event,) = app.storage.query_audit(
                        login(app, "auditor"), request_id=caller.request_id
                    )
                    self.assertEqual(
                        (event.action, event.reason_code), ("bot.resolve", "permission_denied")
                    )
                engine = app.runtimes.resolve("simulated")
                assert isinstance(engine, SimulatedRuntime)
                self.assertEqual(engine.call_count, 0)

    def test_invalid_bot_id_is_audited_without_the_input(self) -> None:
        app = self._start(StorageBackend.MEMORY)
        caller = login(app, "user")
        with self.assertRaises(ValueError):
            app.bots.resolve(caller, "invalid bot")
        (event,) = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual((event.action, event.reason_code), ("bot.resolve", "invalid_input"))
        self.assertNotIn("invalid bot", repr(event))

    def test_unbound_scope_is_traceable_and_cannot_inherit_another_binding(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                app = self._start(backend)
                first = configure_agent(app, "simulated", CONFIG)
                app.bots.bind(login(app, "admin"), "bot-a", first.agent_id, first.version)
                other = replace(login(app, "admin"), scope="another-team")
                with self.assertRaises(LookupError):
                    app.bots.resolve(other, "bot-a")
                auditor = replace(login(app, "auditor"), scope=other.scope)
                events = app.storage.query_audit(auditor, request_id=other.request_id)
                self.assertEqual(
                    [(e.action, e.reason_code) for e in events], [("bot.resolve", "not_found")]
                )
                with self.assertRaises(LookupError):
                    app.bots.bind(other, "bot-a", first.agent_id, first.version)
                local = app.create_agent("另一范围的助手", other)
                app.bots.bind(other, "bot-a", local.agent_id, local.version)
                self.assertEqual(app.bots.resolve(other, "bot-a").agent_id, local.agent_id)
                self.assertEqual(
                    app.bots.resolve(login(app, "admin"), "bot-a").agent_id, first.agent_id
                )
