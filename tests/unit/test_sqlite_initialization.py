import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.storage.sqlite import SQLiteInitializationError, SQLiteStorage


class SQLiteInitializationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory())) / "development.db"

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
