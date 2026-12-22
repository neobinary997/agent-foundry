import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.execution.recovery import recover_interrupted_runs
from agent_foundry.framework.interfaces.submission import (
    ExecutorUnconfirmed,
    Run,
    RunEvent,
    Session,
)
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class SQLiteRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory())) / "recovery.sqlite"
        app = self.enterContext(
            closing(
                start(
                    StorageBackend.SQLITE,
                    sqlite_path=self.path,
                    identity_source=MockIdentitySource(),
                )
            )
        )
        draft = configure_agent(app, "simulated", CONFIG)
        self.actor = login(app, "tester")
        self.binding = app.get_draft_agent(draft, self.actor)
        self.owner = app.storage

    def submit(self, run_id: str) -> Run:
        now = datetime.now(UTC)
        run = Run(run_id, "session-" + run_id, self.actor.request_id, now, "simulated", "model")
        with self.owner.transaction() as tx:
            tx.sessions.insert_session(
                Session(
                    run.session_id,
                    self.actor.principal_kind,
                    self.actor.principal_id,
                    self.actor.scope,
                    self.binding.agent_id,
                    self.binding.version,
                    self.binding.application_revision,
                    self.binding.configuration_fingerprint,
                    run_id,
                    now,
                )
            )
            tx.runs.insert_run(run, 4, self.actor)
            tx.runs.append_event(RunEvent(run_id, 1, now))
        return run

    def test_reopen_alone_cannot_establish_executor_loss(self) -> None:
        pending = self.submit("queued")
        with closing(SQLiteStorage(self.path)) as other:
            with self.assertRaises(ExecutorUnconfirmed), other.transaction() as tx:
                tx.runs.recoverable_runs()
            with self.owner.transaction() as tx:
                self.assertEqual(tx.runs.get_run(pending.run_id), pending)
                self.assertEqual(tx.sessions.list_sessions()[0].active_run_id, pending.run_id)
            self.owner.close()
            with other.transaction() as tx:
                self.assertEqual(tx.runs.recoverable_runs(), (pending,))
                self.assertEqual(tx.runs.get_run(pending.run_id), pending)

    def test_missing_executor_evidence_is_not_proof_of_exit(self) -> None:
        pending = self.submit("unknown")
        self.owner.close()
        copied = self.path.with_name("copy.sqlite")
        copied.write_bytes(self.path.read_bytes())
        with closing(SQLiteStorage(copied)) as other:
            with self.assertRaises(ExecutorUnconfirmed), other.transaction() as tx:
                tx.runs.recoverable_runs()
            with other.transaction() as tx:
                self.assertEqual(tx.runs.get_run(pending.run_id), pending)

    def test_recovery_rolls_back_both_turns_and_their_events_before_retry(self) -> None:
        self.submit("queued")
        self.submit("started")
        with self.owner.transaction() as tx:
            tx.runs.start_run("started", datetime.now(UTC))
        self.owner.close()
        with closing(SQLiteStorage(self.path)) as other:
            with other.transaction() as tx:
                before = tx.runs.list_runs(), tx.runs.list_events(), tx.sessions.list_sessions()
            with self.assertRaisesRegex(OSError, "模拟回滚"), other.transaction() as tx:
                recover_interrupted_runs(tx)
                raise OSError("模拟回滚")
            with other.transaction() as tx:
                self.assertEqual(
                    (tx.runs.list_runs(), tx.runs.list_events(), tx.sessions.list_sessions()),
                    before,
                )
                recover_interrupted_runs(tx)
            with other.transaction() as tx:
                self.assertEqual(
                    [(r.run_id, r.status) for r in tx.runs.list_runs()],
                    [("queued", "CANCELLED"), ("started", "FAILED")],
                )
                self.assertEqual(
                    [e.kind for e in tx.runs.list_events()],
                    ["PENDING", "CANCELLED", "PENDING", "RUNNING", "FAILED"],
                )
                self.assertTrue(all(s.active_run_id is None for s in tx.sessions.list_sessions()))
