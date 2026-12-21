import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.framework.agents import Draft
from agent_foundry.framework.audit import AuditDecision, AuditReason, AuditResult
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.interfaces.agents import DraftConflict
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


class DraftApplicationTests(unittest.TestCase):
    def test_application_saves_without_publishing(self) -> None:
        app = start(StorageBackend.MEMORY)
        self.addCleanup(app.close)
        draft = app.create_agent("助手", context("agent.create"))
        editor = context("editor")
        app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            editor.principal_kind,
            editor.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        saved = app.save_draft(draft, {"engine": "simulated"}, editor)
        with app.storage.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertIsNone(agent.current_release_seq)
            self.assertIsNone(agent.active_plan_id)
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 2), saved)


class SQLiteBindingTests(unittest.TestCase):
    def prepare(self, app: Application[object], editor: CallContext) -> Draft:
        draft = app.create_agent("助手", context("agent.create"))
        app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            editor.principal_kind,
            editor.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        app.resources.save_provider(context("resource.manage"), "model", "模型", CONFIG)
        return draft

    def test_two_connections_cannot_overwrite_a_binding(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "draft.sqlite"
        editors = (context("editor"), replace(context("editor"), principal_id="other"))
        with (
            closing(start(StorageBackend.SQLITE, sqlite_path=path)) as first,
            closing(start(StorageBackend.SQLITE, sqlite_path=path)) as second,
        ):
            draft = self.prepare(first, editors[0])
            other = editors[1]
            first.grants.grant(
                context("grant.manage"),
                draft.agent_id,
                other.principal_kind,
                other.principal_id,
                frozenset({AgentAction.EDIT}),
            )
            first.resources.save_provider(
                context("resource.manage"), "model", "新版", replace(CONFIG, model="model-2")
            )
            barrier = Barrier(2)

            def save(index: int) -> Draft | None:
                app = (first, second)[index]
                barrier.wait(timeout=10)
                try:
                    return app.save_draft(
                        draft, {"resources": (("model", index + 1),)}, editors[index]
                    )
                except DraftConflict:
                    return None

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(save, (0, 1)))
            (winner,) = [result for result in results if result is not None]
            self.assertEqual(winner.resources, (("model", results.index(winner) + 1),))
            loser = results.index(None)
            retry = first.save_draft(
                winner,
                {"resources": (("model", loser + 1),)},
                replace(context("editor"), principal_id=editors[loser].principal_id),
            )
            self.assertEqual(retry.resources, (("model", loser + 1),))

        with (
            closing(start(StorageBackend.SQLITE, sqlite_path=path)) as reopened,
            reopened.storage.transaction() as tx,
        ):
            for version, expected in enumerate((draft, winner, retry), start=1):
                self.assertEqual(tx.agents.get_draft(draft.agent_id, version), expected)

    def test_failed_binding_rolls_back_revision_and_success_audit(self) -> None:
        for point in ("agent_resources", "audit_logs", "COMMIT"):
            with self.subTest(point=point), TemporaryDirectory() as directory:
                self.check_rollback(Path(directory) / "draft.sqlite", point)

    def check_rollback(self, path: Path, point: str) -> None:
        connection = sqlite3.connect(path, isolation_level=None, cached_statements=0)
        with patch("sqlite3.connect", return_value=connection):
            app = start(StorageBackend.SQLITE, sqlite_path=path)
        writing = False

        def authorize(code: int, name: str | None, *_: str | None) -> int:
            nonlocal writing
            # 只拦截草稿事务，放行独立的授权决定和失败审计。
            if code == sqlite3.SQLITE_INSERT and name == "agent_versions":
                writing = True
            if (
                writing
                and name == point
                and code in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_TRANSACTION)
            ):
                writing = False
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        editor = context("editor")
        binding = (("model", 1),)
        with closing(app):
            draft = self.prepare(app, editor)
            connection.set_authorizer(authorize)
            with self.assertRaises(sqlite3.DatabaseError) as caught:
                app.save_draft(draft, {"resources": binding}, editor)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_AUTH)

        with closing(start(StorageBackend.SQLITE, sqlite_path=path)) as reopened:
            with reopened.storage.transaction() as tx:
                self.assertEqual(tx.agents.get_draft(draft.agent_id, 1), draft)
                self.assertIsNone(tx.agents.get_draft(draft.agent_id, 2))
            decision, failure = reopened.storage.query_audit(
                context("audit.read"), request_id=editor.request_id
            )
            self.assertEqual(decision.decision, AuditDecision.ALLOW)
            self.assertEqual(failure.result, AuditResult.FAILURE)
            self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)
            retry = reopened.save_draft(draft, {"resources": binding}, context("editor"))
            self.assertEqual((retry.version, retry.resources), (2, binding))
