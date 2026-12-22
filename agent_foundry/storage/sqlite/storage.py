import fcntl
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import BinaryIO

from agent_foundry.framework.audit import AuditedStorage, AuditEvent
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.framework.interfaces.submission import ExecutorUnconfirmed

from .agents import SQLiteAgents
from .audit import SQLiteAudit, restore_event
from .channels import SQLiteChannels
from .grants import SQLiteGrants
from .resources import SQLiteResources
from .runs import SQLiteRuns
from .schema import SQLiteInitializationError, initialize
from .sessions import SQLiteSessions


class _ExecutorLock:
    """同一库的执行者共享锁，只有所有执行者均退出后才允许恢复。"""

    def __init__(self, database: Path) -> None:
        self._path = database.with_name(database.name + "-executors")
        self._file: BinaryIO | None = None

    def register(self) -> None:
        if self._file is not None:
            return
        handle = self._path.open("a+b")
        try:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BaseException:
            handle.close()
            raise
        self._file = handle

    def confirm_loss(self) -> None:
        # BEGIN IMMEDIATE 阻止新提交，探测不能新建丢失的锁文件。
        try:
            with self._path.open("r+b") as probe:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ExecutorUnconfirmed("无法确认原执行者已失效") from error

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


class _Transaction:
    def __init__(self, connection: sqlite3.Connection, executors: _ExecutorLock) -> None:
        self._connection: sqlite3.Connection | None = connection
        self.executors = executors
        self.audit = SQLiteAudit(self)
        self.agents = SQLiteAgents(self)
        self.channels = SQLiteChannels(self)
        self.grants = SQLiteGrants(self)
        self.resources = SQLiteResources(self)
        self.sessions = SQLiteSessions(self)
        self.runs = SQLiteRuns(self)

    @property
    def connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("存储事务已结束")
        return self._connection

    def close(self) -> None:
        self._connection = None


class SQLiteStorage(AuditedStorage):
    def __init__(self, path: Path) -> None:
        self._lock = RLock()
        try:
            self._executors = _ExecutorLock(path.resolve())
            connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
            try:
                initialize(connection)
            except BaseException:
                connection.close()
                raise
        except (sqlite3.Error, ValueError, OSError) as exc:
            raise SQLiteInitializationError("SQLite 初始化失败") from exc
        connection.row_factory = sqlite3.Row
        self._connection: sqlite3.Connection | None = connection

    @property
    def persistent_audit(self) -> bool:
        return True

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None
                self._executors.close()

    def _open_connection(self) -> sqlite3.Connection:
        if self._connection is None:
            raise RuntimeError("SQLite 存储已关闭")
        return self._connection

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            connection = self._open_connection()
            if connection.in_transaction:
                raise RuntimeError("SQLite 不支持嵌套事务")
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                tx = _Transaction(connection, self._executors)
                try:
                    yield tx
                    tx.sessions.validate_commit()
                    tx.runs.validate_commit()
                finally:
                    tx.close()

    def _read_audit(
        self, scope: str, request_id: str | None, exclude_audit_id: str
    ) -> tuple[AuditEvent, ...]:
        with self._lock:
            rows = self._open_connection().execute(
                """
                SELECT audit_logs.*, agent_permissions.principal_kind AS grant_kind,
                    agent_permissions.principal_id AS grant_principal
                FROM audit_logs LEFT JOIN agent_permissions USING (grant_id)
                WHERE audit_logs.scope = ? AND (? IS NULL OR audit_logs.request_id = ?) AND audit_id != ?
                ORDER BY audit_logs.rowid
                """,
                (scope, request_id, request_id, exclude_audit_id),
            )
            return tuple(restore_event(row) for row in rows)
