import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.channels.mock_identity import DEVELOPMENT_SCOPE
from agent_foundry.framework.interfaces.agents import BotBinding, Draft
from agent_foundry.storage.sqlite import SQLiteInitializationError, SQLiteStorage
from agent_foundry.storage.sqlite.agents import AGENT_SCHEMA
from agent_foundry.storage.sqlite.audit import AUDIT_SCHEMA
from agent_foundry.storage.sqlite.grants import GRANT_SCHEMA
from agent_foundry.storage.sqlite.resources import RESOURCE_SCHEMA
from agent_foundry.storage.sqlite.runs import RUN_SCHEMA
from agent_foundry.storage.sqlite.sessions import SESSION_SCHEMA
from tests.mock_accounts import login


class SQLiteInitializationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory())) / "development.db"

    def create_previous_database(self) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            for schema in (
                AUDIT_SCHEMA,
                RESOURCE_SCHEMA,
                AGENT_SCHEMA,
                GRANT_SCHEMA,
                SESSION_SCHEMA,
                RUN_SCHEMA,
            ):
                for ddl in schema.values():
                    db.execute(ddl)
            db.execute("INSERT INTO agents VALUES ('report', '报告', 1, NULL, NULL)")
            db.execute("INSERT INTO agent_versions VALUES ('report', 1, '汇总', NULL, 'v1')")
            db.execute(
                "INSERT INTO bot_bindings VALUES (?, 'checked', 'report', 1)", (DEVELOPMENT_SCOPE,)
            )

    def test_previous_schema_upgrade_preserves_draft_and_explicit_binding(self) -> None:
        self.create_previous_database()

        def open_app() -> Application[object]:
            return start(
                StorageBackend.SQLITE,
                sqlite_path=self.path,
                identity_source=MockIdentitySource(),
                channel_key=b"k" * 32,
            )

        with closing(open_app()) as app:
            checked = app.bots.resolve(login(app, "admin"), "checked")
            self.assertEqual(checked, BotBinding("report", 1))
            self.assertEqual(app.channels.list(login(app, "admin")), ())
            instance = app.channels.create(
                login(app, "admin"),
                name="checked",
                channel="feishu",
                application_id="app",
                method="websocket",
                credentials={"app_secret": "synthetic"},
            )
            self.assertNotEqual(instance.instance_id, "checked")
            self.assertIsNone(instance.target)
            app.bots.bind(
                login(app, "admin"), instance.instance_id, checked.agent_id, checked.version
            )
            app.mappings.bind(login(app, "admin"), instance.instance_id, "sender", "tester")

        with closing(open_app()) as reopened:
            self.assertEqual(reopened.bots.resolve(login(reopened, "admin"), "checked"), checked)
            restored = reopened.channels.get(login(reopened, "admin"), instance.instance_id)
            self.assertEqual(restored.target, checked)
            self.assertEqual(
                reopened.mappings.list(login(reopened, "admin"), instance.instance_id),
                (("sender", "tester"),),
            )
            with reopened.storage.transaction() as tx:
                self.assertEqual(
                    tx.agents.get_draft("report", 1),
                    Draft("report", 1, "汇总", application_revision="v1"),
                )
                stored = tx.channels.find_application("feishu", "app")
                assert stored is not None
                self.assertEqual(stored.instance_id, instance.instance_id)
                ciphertext = tx.channels.get_credential(stored.credential_ref)
                assert ciphertext is not None
                self.assertTrue(ciphertext)
                self.assertNotIn(b"synthetic", ciphertext)

    def test_incomplete_upgrade_is_not_accepted_as_previous_schema(self) -> None:
        self.create_previous_database()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE channel_instances (instance_id TEXT)")
            before = db.execute("SELECT * FROM sqlite_schema").fetchall()
        with self.assertRaises(SQLiteInitializationError):
            SQLiteStorage(self.path).close()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM sqlite_schema").fetchall(), before)

    def test_existing_schema_without_audit_constraints_is_not_repaired(self) -> None:
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                """
                CREATE TABLE audit_logs (
                    audit_id TEXT, occurred_at TEXT, principal_kind TEXT,
                    principal_id TEXT, scope TEXT, request_id TEXT, action TEXT,
                    target_id TEXT, decision TEXT, result TEXT, reason_code TEXT,
                    session_id TEXT, run_id TEXT
                )
                """
            )
            before = db.execute("SELECT * FROM sqlite_schema").fetchall()
        with self.assertRaises(SQLiteInitializationError):
            SQLiteStorage(self.path).close()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM sqlite_schema").fetchall(), before)

    def test_unexpected_trigger_cannot_silently_discard_audits(self) -> None:
        SQLiteStorage(self.path).close()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                """
                CREATE TRIGGER ignore_audit BEFORE INSERT ON audit_logs
                BEGIN SELECT RAISE(IGNORE); END
                """
            )
        with self.assertRaises(SQLiteInitializationError):
            SQLiteStorage(self.path).close()

    def test_in_memory_database_cannot_claim_persistent_audit(self) -> None:
        with self.assertRaises(SQLiteInitializationError):
            SQLiteStorage(Path(":memory:")).close()

    def test_read_only_database_file_is_rejected(self) -> None:
        SQLiteStorage(self.path).close()
        self.path.chmod(0o400)
        self.addCleanup(self.path.chmod, 0o600)
        with self.assertRaises(SQLiteInitializationError):
            SQLiteStorage(self.path).close()

    def test_existing_database_requires_durable_transactions_and_write_access(self) -> None:
        SQLiteStorage(self.path).close()
        for pragma in ("query_only = ON", "journal_mode = OFF", "synchronous = OFF"):
            with self.subTest(pragma=pragma), closing(sqlite3.connect(self.path)) as db:
                db.execute(f"PRAGMA {pragma}")
                with (
                    patch("sqlite3.connect", return_value=db),
                    self.assertRaises(SQLiteInitializationError),
                ):
                    SQLiteStorage(self.path).close()

    def test_existing_database_requires_an_actual_audit_write_and_rollback(self) -> None:
        SQLiteStorage(self.path).close()
        for failure in ("write", "ignore", "rollback"):

            def authorize(
                code: int,
                operation: str | None,
                argument: str | None,
                database: str | None,
                trigger: str | None,
                failure: str = failure,
            ) -> int:
                write = code == sqlite3.SQLITE_INSERT and operation == "audit_logs"
                rollback = operation == "ROLLBACK"
                if failure == "ignore" and write:
                    return sqlite3.SQLITE_IGNORE
                if (failure == "write" and write) or (failure == "rollback" and rollback):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            with self.subTest(failure=failure), closing(sqlite3.connect(self.path)) as db:
                db.set_authorizer(authorize)
                with (
                    patch("sqlite3.connect", return_value=db),
                    self.assertRaises(SQLiteInitializationError),
                ):
                    SQLiteStorage(self.path).close()
