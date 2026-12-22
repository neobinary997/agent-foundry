import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.runtime import ModelUsage, UsageGranularity, UsageSource
from agent_foundry.framework.interfaces.usage import TURN_RECORD_ID, UsageRecord
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


async def completed_run(app: Application[object]) -> str:
    entry = app.get_draft_agent(configure_agent(app, "simulated", CONFIG), login(app, "tester"))
    handle = await entry.execute("合成", login(app, "tester"))
    await app.wait(handle.id, login(app, "tester"))
    return handle.id


class UsageStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_committed_usage_is_idempotent_and_survives_reopen(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "usage.sqlite"
        app = start(StorageBackend.SQLITE, sqlite_path=path, identity_source=MockIdentitySource())
        try:
            run_id = await completed_run(app)
            record = UsageRecord(
                run_id,
                UsageSource.RUNTIME,
                TURN_RECORD_ID,
                "provider",
                "model",
                ModelUsage(UsageSource.RUNTIME, UsageGranularity.TURN, 0, None, 1),
            )
            with app.storage.transaction() as tx:
                tx.runs.append_usage(record)
                tx.runs.append_usage(record)
                self.assertEqual(tx.runs.list_usage(run_id), (record,))
            with self.assertRaises(ValueError), app.storage.transaction() as tx:
                tx.runs.append_usage(replace(record, model="other"))
        finally:
            app.close()
        from agent_foundry.storage.sqlite import SQLiteStorage

        with closing(SQLiteStorage(path)) as reopened, reopened.transaction() as tx:
            self.assertEqual(tx.runs.list_usage(run_id), (record,))

    async def test_memory_and_sqlite_reject_overlapping_granularity_and_rollback(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend):
                path = Path(self.enterContext(TemporaryDirectory())) / "usage.sqlite"
                app = start(
                    backend,
                    sqlite_path=path if backend == StorageBackend.SQLITE else None,
                    identity_source=MockIdentitySource(),
                )
                try:
                    run_id = await completed_run(app)
                    record = UsageRecord(
                        run_id,
                        UsageSource.RUNTIME,
                        uuid4(),
                        None,
                        None,
                        ModelUsage(UsageSource.RUNTIME, UsageGranularity.CALL, None, 0),
                    )
                    with (
                        self.assertRaisesRegex(RuntimeError, "rollback"),
                        app.storage.transaction() as tx,
                    ):
                        tx.runs.append_usage(record)
                        raise RuntimeError("rollback")
                    with app.storage.transaction() as tx:
                        self.assertEqual(tx.runs.list_usage(run_id), ())
                        tx.runs.append_usage(record)
                        tx.runs.append_usage(record)
                        second = replace(record, source_record_id=uuid4(), usage_id=uuid4())
                        with self.assertRaisesRegex(ValueError, "用量 ID 重复"):
                            tx.runs.append_usage(replace(second, usage_id=record.usage_id))
                        tx.runs.append_usage(second)
                        self.assertEqual(tx.runs.list_usage(run_id), (record, second))
                    with self.assertRaises(ValueError), app.storage.transaction() as tx:
                        tx.runs.append_usage(
                            replace(
                                record,
                                usage=ModelUsage(UsageSource.RUNTIME, UsageGranularity.TURN),
                                source_record_id=TURN_RECORD_ID,
                                usage_id=uuid4(),
                            )
                        )
                    with app.storage.transaction() as tx:
                        self.assertEqual(tx.runs.list_usage(run_id), (record, second))
                finally:
                    app.close()

    async def test_sqlite_complete_previous_schemas_support_response_evidence(self) -> None:
        import sqlite3

        from agent_foundry.storage.sqlite import SQLiteStorage
        from agent_foundry.storage.sqlite.schema import _PRE_EVIDENCE_SCHEMA, _PRE_USAGE_SCHEMA

        for schema in (_PRE_USAGE_SCHEMA, _PRE_EVIDENCE_SCHEMA):
            path = Path(self.enterContext(TemporaryDirectory())) / "previous.sqlite"
            with closing(sqlite3.connect(path)) as connection:
                for sql in schema.values():
                    connection.execute(sql)
                connection.commit()
            app = start(
                StorageBackend.SQLITE, sqlite_path=path, identity_source=MockIdentitySource()
            )
            with closing(app):
                run_id = await completed_run(app)
                record = UsageRecord(
                    run_id,
                    UsageSource.PROVIDER,
                    TURN_RECORD_ID,
                    None,
                    None,
                    None,
                    granularity=UsageGranularity.TURN,
                )
                with app.storage.transaction() as tx:
                    self.assertEqual(tx.runs.list_usage(run_id), ())
                    tx.runs.append_usage(record)
            with closing(SQLiteStorage(path)) as storage, storage.transaction() as tx:
                self.assertEqual(tx.runs.list_usage(run_id), (record,))

    async def test_memory_concurrent_usage_id_conflict_is_rejected_at_commit(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        try:
            run_id = await completed_run(app)
            first = UsageRecord(
                run_id,
                UsageSource.RUNTIME,
                uuid4(),
                None,
                None,
                ModelUsage(UsageSource.RUNTIME, UsageGranularity.CALL),
            )
            second = replace(first, source_record_id=uuid4())
            with (
                self.assertRaisesRegex(ValueError, "用量 ID 重复"),
                app.storage.transaction() as outer,
            ):
                outer.runs.append_usage(first)
                with app.storage.transaction() as inner:
                    inner.runs.append_usage(second)
            with app.storage.transaction() as tx:
                self.assertEqual(tx.runs.list_usage(run_id), (second,))
        finally:
            app.close()
