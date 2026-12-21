import json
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
from agent_foundry.framework.authorization import (
    AgentAction,
    AgentGrant,
    CallContext,
    GrantKey,
    PrincipalKind,
)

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
            grant_id TEXT REFERENCES agent_permissions(grant_id),
            grant_expires_at TEXT,
            grant_revoked INTEGER NOT NULL CHECK (grant_revoked IN (0, 1)),
            granted_actions TEXT NOT NULL,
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
    actions = json.dumps(sorted(event.granted_actions))
    expires_at = event.grant_expires_at.isoformat() if event.grant_expires_at else None
    if event.grant_id is not None:
        linked = connection.execute(
            """SELECT 1 FROM agent_permissions
            WHERE grant_id = ? AND scope = ? AND agent_id = ?
            AND actions = ? AND expires_at IS ? AND revoked = ?""",
            (
                event.grant_id,
                event.scope,
                event.target_id,
                actions,
                expires_at,
                event.grant_revoked,
            ),
        ).fetchone()
        if linked is None:
            raise ValueError("授权审计与当前授权不匹配")
    try:
        connection.execute(
            """
            INSERT INTO audit_logs (
                audit_id, occurred_at, principal_kind, principal_id, scope, request_id,
                action, target_id, decision, result, reason_code, session_id, run_id,
                grant_id, grant_expires_at, grant_revoked, granted_actions
            ) VALUES (
                :audit_id, :occurred_at, :principal_kind, :principal_id, :scope, :request_id,
                :action, :target_id, :decision, :result, :reason_code, :session_id, :run_id,
                :grant_id, :grant_expires_at, :grant_revoked, :granted_actions
            )
            """,
            asdict(event)
            | {
                "occurred_at": event.occurred_at.isoformat(),
                "grant_expires_at": expires_at,
                "granted_actions": actions,
            },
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
    grant = None
    if row["grant_id"] is not None:
        grant = AgentGrant(
            row["grant_id"],
            GrantKey(
                PrincipalKind(row["grant_kind"]),
                row["grant_principal"],
                row["scope"],
                row["target_id"],
            ),
            frozenset(AgentAction(value) for value in json.loads(row["granted_actions"])),
            datetime.fromisoformat(row["grant_expires_at"]) if row["grant_expires_at"] else None,
            bool(row["grant_revoked"]),
        )
    return AuditEvent(
        context,
        grant=grant,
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
