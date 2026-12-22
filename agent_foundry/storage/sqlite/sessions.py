import sqlite3
import sys
from collections.abc import Iterator
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from agent_foundry.framework.authorization import PrincipalKind
from agent_foundry.framework.interfaces.submission import (
    Message,
    RecoveryMapping,
    Run,
    Session,
    SessionConflict,
    SessionCursor,
)

if TYPE_CHECKING:
    from .storage import _Transaction


SESSION_SCHEMA = {
    "sessions": """
        CREATE TABLE sessions (
            session_id TEXT PRIMARY KEY NOT NULL,
            principal_kind TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            scope TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            version INTEGER NOT NULL CHECK (version > 0),
            application_revision TEXT NOT NULL,
            configuration_fingerprint TEXT NOT NULL,
            active_run_id TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (agent_id, version) REFERENCES agent_versions(agent_id, version),
            FOREIGN KEY (session_id, active_run_id) REFERENCES runs(session_id, run_id)
                DEFERRABLE INITIALLY DEFERRED
        )
    """,
    "messages": """
        CREATE TABLE messages (
            message_id TEXT PRIMARY KEY NOT NULL,
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            run_id TEXT NOT NULL,
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            body TEXT NOT NULL,
            created_at TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            UNIQUE (session_id, sequence),
            UNIQUE (run_id, role),
            FOREIGN KEY (session_id, run_id) REFERENCES runs(session_id, run_id)
                DEFERRABLE INITIALLY DEFERRED
        )
    """,
    "session_mappings": """
        CREATE TABLE session_mappings (
            session_id TEXT PRIMARY KEY NOT NULL REFERENCES sessions(session_id),
            engine TEXT NOT NULL,
            native_session_id TEXT NOT NULL,
            history_ref TEXT NOT NULL
        )
    """,
}


class SQLiteSessions:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction
        self._claims: dict[str, str] = {}

    @staticmethod
    def _session(row: sqlite3.Row) -> Session:
        return Session(
            row["session_id"],
            PrincipalKind(row["principal_kind"]),
            row["principal_id"],
            row["scope"],
            row["agent_id"],
            row["version"],
            row["application_revision"],
            row["configuration_fingerprint"],
            row["active_run_id"],
            datetime.fromisoformat(row["created_at"]),
        )

    def get_session(self, session_id: str) -> Session | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return self._session(row) if row is not None else None

    def insert_session(self, session: Session) -> None:
        if session.active_run_id is None:
            raise ValueError("会话须关联执行")
        if self.get_session(session.session_id) is not None:
            raise ValueError("会话 ID 重复")
        if type(session.version) is not int or session.version < 1:
            raise ValueError("草稿修订无效")
        if self._transaction.agents.get_draft(session.agent_id, session.version) is None:
            raise LookupError("草稿修订不存在")
        self._transaction.connection.execute(
            """INSERT INTO sessions
            (session_id, principal_kind, principal_id, scope, agent_id, version,
             application_revision, configuration_fingerprint, active_run_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session.session_id,
                session.principal_kind.value,
                session.principal_id,
                session.scope,
                session.agent_id,
                session.version,
                session.application_revision,
                session.configuration_fingerprint,
                session.active_run_id,
                session.created_at.isoformat(),
            ),
        )

    def claim_session(self, mapping: RecoveryMapping, run_id: str) -> None:
        if run_id in self._claims or self._transaction.runs.get_run(run_id) is not None:
            raise ValueError("执行 ID 重复")
        # BEGIN IMMEDIATE 保证复核原生历史位置到占用会话之间没有其他写者。
        if self.get_recovery_mapping(mapping.session_id) != mapping:
            raise SessionConflict("原生历史已变化")
        claimed = self._transaction.connection.execute(
            """UPDATE sessions SET active_run_id = ?
            WHERE session_id = ? AND active_run_id IS NULL""",
            (run_id, mapping.session_id),
        )
        if claimed.rowcount != 1:
            raise SessionConflict("会话已被占用")
        self._claims[run_id] = mapping.session_id

    def validate_commit(self) -> None:
        for run_id, session_id in self._claims.items():
            if not self._transaction.runs.submitted_for(run_id, session_id):
                raise ValueError("会话须关联执行")

    def consume_mapping(self, session_id: str, run_id: str) -> None:
        if not self._transaction.runs.started_for(run_id, session_id):
            raise ValueError("须随本轮启动使用原生映射")
        deleted = self._transaction.connection.execute(
            "DELETE FROM session_mappings WHERE session_id = ?", (session_id,)
        )
        if deleted.rowcount != 1:
            raise SessionConflict("原生历史已变化")

    def get_recovery_mapping(self, session_id: str) -> RecoveryMapping | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM session_mappings WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        return RecoveryMapping(
            row["session_id"], row["engine"], row["native_session_id"], row["history_ref"]
        )

    def list_sessions(self) -> tuple[Session, ...]:
        return tuple(
            self._session(row)
            for row in self._transaction.connection.execute("SELECT * FROM sessions ORDER BY rowid")
        )

    def recent_sessions(
        self, kind: PrincipalKind, principal_id: str, scope: str, cursor: SessionCursor | None
    ) -> Iterator[tuple[Session, SessionCursor]]:
        # 游标会返回给调用方，先按归属过滤再编号，避免暴露其他主体的活动量。
        rows = self._transaction.connection.execute(
            """WITH activity AS (
                SELECT session_id, ROW_NUMBER() OVER (ORDER BY runs.rowid) AS position
                FROM runs JOIN sessions USING (session_id)
                WHERE principal_kind = ? AND principal_id = ? AND scope = ?
            ), recent AS (
                SELECT session_id, MAX(position) AS position
                FROM activity WHERE position <= ? GROUP BY session_id
            )
            SELECT sessions.*, position, (SELECT MAX(position) FROM recent) AS snapshot
            FROM sessions JOIN recent USING (session_id)
            WHERE position < ? ORDER BY position DESC""",
            (
                kind.value,
                principal_id,
                scope,
                min(cursor.snapshot, sys.maxsize) if cursor else sys.maxsize,
                min(cursor.before, sys.maxsize) if cursor else sys.maxsize,
            ),
        )
        for row in rows:
            yield self._session(row), SessionCursor(row["snapshot"], row["position"])

    @staticmethod
    def _message(row: sqlite3.Row) -> Message:
        return Message(
            row["message_id"],
            row["session_id"],
            row["run_id"],
            row["sequence"],
            row["body"],
            datetime.fromisoformat(row["created_at"]),
            row["role"],
        )

    def _next_sequence(self, session_id: str) -> int:
        return int(
            self._transaction.connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM messages WHERE session_id = ?",
                (session_id,),
            ).fetchone()[0]
        )

    def _insert_message(self, message: Message) -> None:
        self._transaction.connection.execute(
            """INSERT INTO messages (message_id, session_id, run_id, sequence, body, created_at, role)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                message.message_id,
                message.session_id,
                message.run_id,
                message.sequence,
                message.body,
                message.created_at.isoformat(),
                message.role,
            ),
        )

    def append_message(self, message: Message) -> None:
        if not self._transaction.runs.submitted_for(message.run_id, message.session_id):
            raise ValueError("用户消息须与本轮执行一起提交")
        if (
            type(message.sequence) is not int
            or message.role != "user"
            or message.sequence != self._next_sequence(message.session_id)
        ):
            raise ValueError("用户消息序号无效")
        self._insert_message(message)

    def require_occupancy(self, run: Run) -> None:
        occupied = self._transaction.connection.execute(
            "SELECT 1 FROM sessions WHERE session_id = ? AND active_run_id = ?",
            (run.session_id, run.run_id),
        ).fetchone()
        if occupied is None:
            raise RuntimeError("执行未占用会话")

    def release_session(
        self, session_id: str, run_id: str, *, reply: str | None, mapping: RecoveryMapping | None
    ) -> None:
        run = self._transaction.runs.get_run(run_id)
        if run is None or run.ended_at is None or run.session_id != session_id:
            raise ValueError("释放会话须与本轮终态一起提交")
        self.require_occupancy(run)
        if run.error_code is not None and (reply is not None or mapping is not None):
            raise ValueError("失败执行只能记录错误类别")
        if mapping is not None and (
            mapping.session_id != session_id
            or mapping.engine != run.engine
            or not mapping.native_session_id
            or not mapping.history_ref
        ):
            raise ValueError("原生历史与执行不匹配")
        connection = self._transaction.connection
        if reply is not None:
            self._insert_message(
                Message(
                    uuid4().hex,
                    session_id,
                    run_id,
                    self._next_sequence(session_id),
                    reply,
                    run.ended_at,
                    "assistant",
                )
            )
        if mapping is not None:
            connection.execute(
                """INSERT INTO session_mappings (session_id, engine, native_session_id, history_ref)
                VALUES (?, ?, ?, ?)""",
                (session_id, mapping.engine, mapping.native_session_id, mapping.history_ref),
            )
        connection.execute(
            "UPDATE sessions SET active_run_id = NULL WHERE session_id = ?", (session_id,)
        )

    def message_page(self, session_id: str, after_sequence: int, limit: int) -> tuple[Message, ...]:
        return tuple(
            self._message(row)
            for row in self._transaction.connection.execute(
                """SELECT * FROM messages WHERE session_id = ? AND sequence > ?
            ORDER BY sequence LIMIT ?""",
                (session_id, after_sequence, limit),
            )
        )

    def list_messages(self) -> tuple[Message, ...]:
        return tuple(
            self._message(row)
            for row in self._transaction.connection.execute("SELECT * FROM messages ORDER BY rowid")
        )
