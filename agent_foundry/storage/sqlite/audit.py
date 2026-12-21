import sqlite3
from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.authorization import CallContext, PrincipalKind

if TYPE_CHECKING:
    from .storage import _Transaction


AUDIT_SCHEMA = {
    "audit_logs": """
        CREATE TABLE audit_logs (
            audit_id TEXT PRIMARY KEY NOT NULL,
            occurred_at TEXT NOT NULL,
            principal_kind TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            scope TEXT NOT NULL,
            request_id TEXT NOT NULL,
            action TEXT NOT NULL,
            target_id TEXT NOT NULL,
            decision TEXT,
            result TEXT,
            reason_code TEXT,
            session_id TEXT,
            run_id TEXT,
            CHECK ((decision IS NULL) != (result IS NULL))
        )
    """
}


class SQLiteAudit:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction

    def append(self, event: AuditEvent) -> None:
        append_event(self._transaction.connection, event)


def append_event(connection: sqlite3.Connection, event: AuditEvent) -> None:
    if event.grant_id is not None:
        raise NotImplementedError("SQLite 尚未接入授权快照审计")
    try:
        connection.execute(
            """
            INSERT INTO audit_logs (
                audit_id, occurred_at, principal_kind, principal_id, scope, request_id,
                action, target_id, decision, result, reason_code, session_id, run_id
            ) VALUES (
                :audit_id, :occurred_at, :principal_kind, :principal_id, :scope, :request_id,
                :action, :target_id, :decision, :result, :reason_code, :session_id, :run_id
            )
            """,
            asdict(event) | {"occurred_at": event.occurred_at.isoformat()},
        )
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY:
            raise ValueError("审计 ID 重复") from exc
        raise


def restore_event(row: sqlite3.Row) -> AuditEvent:
    context = CallContext(
        PrincipalKind(row["principal_kind"]),
        row["principal_id"],
        row["scope"],
        frozenset(),
        row["request_id"],
    )
    return AuditEvent(
        context,
        audit_id=row["audit_id"],
        occurred_at=datetime.fromisoformat(row["occurred_at"]),
        action=AuditAction(row["action"]),
        target_id=row["target_id"],
        decision=AuditDecision(row["decision"]) if row["decision"] is not None else None,
        result=AuditResult(row["result"]) if row["result"] is not None else None,
        reason_code=AuditReason(row["reason_code"]) if row["reason_code"] is not None else None,
        session_id=row["session_id"],
        run_id=row["run_id"],
    )
