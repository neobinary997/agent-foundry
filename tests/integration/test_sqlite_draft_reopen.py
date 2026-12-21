import multiprocessing
import unittest
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.applications import Handler
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.agents import Draft, DraftAgent, DraftConfigurationError
from agent_foundry.framework.audit import AuditReason
from agent_foundry.framework.authorization import AgentAction
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


def identity(value: str) -> str:
    return value


def reopen_draft(path: Path, agent_id: str, version: int) -> tuple[DraftAgent, Draft]:
    with closing(start(StorageBackend.SQLITE, sqlite_path=path)) as app:
        reference = Draft(agent_id, version)
        try:
            app.get_draft_agent(reference, context("debug"))
        except DraftConfigurationError as error:
            assert error.reason == AuditReason.HANDLER_UNAVAILABLE
        else:
            raise AssertionError("缺失原处理器时必须拒绝")
        app.handlers.register("report-v1", Handler(identity, identity))
        entry = app.get_draft_agent(reference, context("debug"))
        updated = app.save_draft(reference, {"instructions": "继续编辑"}, context("editor"))
        return entry, updated


class SQLiteDraftReopenTests(unittest.TestCase):
    def test_fresh_process_uses_original_binding_and_current_grants(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "draft.sqlite"
        with closing(start(StorageBackend.SQLITE, sqlite_path=path)) as app:
            app.handlers.register("report-v1", Handler(identity, identity))
            draft = app.create_agent("报告", context("agent.create"))
            actor = context("editor")
            app.grants.grant(
                context("grant.manage"),
                draft.agent_id,
                actor.principal_kind,
                actor.principal_id,
                frozenset({AgentAction.EDIT, AgentAction.DEBUG}),
            )
            app.resources.save_provider(context("resource.manage"), "model", "模型", CONFIG)
            configured = app.save_draft(
                draft,
                {
                    "instructions": "汇总",
                    "engine": "simulated",
                    "resources": (("model", 1),),
                    "application_revision": "report-v1",
                },
                actor,
            )
            original = app.get_draft_agent(configured, actor)
            app.resources.save_provider(
                context("resource.manage"), "model", "更新", replace(CONFIG, model="updated")
            )
            self.assertEqual(app.get_draft_agent(configured, actor), original)
            for bindings, error in (
                ((("missing", 1),), LookupError),
                ((("model", 1), ("model", 1)), ValueError),
            ):
                with self.assertRaises(error):
                    app.save_draft(configured, {"resources": bindings}, actor)
            with app.storage.transaction() as tx:
                self.assertIsNone(tx.agents.get_draft(draft.agent_id, 3))
        with ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            entry, updated = pool.submit(
                reopen_draft, path, draft.agent_id, configured.version
            ).result()
        self.assertEqual(entry, original)
        self.assertEqual(entry.provider_revision, 1)
        self.assertEqual(entry.application_revision, "report-v1")
        self.assertTrue(entry.configuration_fingerprint)
        self.assertEqual(updated.version, 3)
        self.assertEqual(updated.resources, configured.resources)
        with (
            closing(start(StorageBackend.SQLITE, sqlite_path=path)) as reopened,
            reopened.storage.transaction() as tx,
        ):
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 1), draft)
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 2), configured)
            latest = tx.agents.get_draft(draft.agent_id, 3)
            assert latest is not None
            self.assertEqual(latest, updated)
            self.assertEqual(latest.instructions, "继续编辑")
            self.assertEqual(latest.resources, configured.resources)
