import json
import sqlite3
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from agent_foundry.framework.authorization import AgentAction, AgentGrant, GrantKey

if TYPE_CHECKING:
    from .storage import _Transaction

GRANT_SCHEMA = {
    "agent_permissions": """
        CREATE TABLE agent_permissions (
            grant_id TEXT PRIMARY KEY NOT NULL,
            principal_kind TEXT NOT NULL,
            principal_id TEXT NOT NULL,
            scope TEXT NOT NULL,
            agent_id TEXT NOT NULL REFERENCES agents(agent_id),
            actions TEXT NOT NULL,
            expires_at TEXT,
            revoked INTEGER NOT NULL CHECK (revoked IN (0, 1)),
            UNIQUE (principal_kind, principal_id, scope, agent_id)
        )
    """
}


class SQLiteGrants:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction

    def get_grant_record(self, key: GrantKey) -> AgentGrant | None:
        row = self._transaction.connection.execute(
            """SELECT * FROM agent_permissions WHERE principal_kind = ? AND principal_id = ?
            AND scope = ? AND agent_id = ?""",
            (key.principal_kind, key.principal_id, key.scope, key.agent_id),
        ).fetchone()
        if row is None:
            return None
        return AgentGrant(
            row["grant_id"],
            key,
            frozenset(AgentAction(value) for value in json.loads(row["actions"])),
            datetime.fromisoformat(row["expires_at"]) if row["expires_at"] else None,
            bool(row["revoked"]),
        )

    def get_grant(self, key: GrantKey, *, at: datetime | None = None) -> AgentGrant | None:
        grant = self.get_grant_record(key)
        return (
            grant
            if grant and grant.active_at(at if at is not None else datetime.now(UTC))
            else None
        )

    def save_grant(self, grant: AgentGrant) -> None:
        if self._transaction.agents.get_agent(grant.key.agent_id) is None:
            raise LookupError("Agent 不存在")
        try:
            saved = self._transaction.connection.execute(
                """INSERT INTO agent_permissions
                (grant_id, principal_kind, principal_id, scope, agent_id, actions, expires_at, revoked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(principal_kind, principal_id, scope, agent_id) DO UPDATE SET
                    actions = excluded.actions, expires_at = excluded.expires_at,
                    revoked = excluded.revoked
                WHERE agent_permissions.grant_id = excluded.grant_id""",
                (
                    grant.grant_id,
                    grant.key.principal_kind,
                    grant.key.principal_id,
                    grant.key.scope,
                    grant.key.agent_id,
                    json.dumps(sorted(grant.actions)),
                    grant.expires_at.isoformat() if grant.expires_at else None,
                    grant.revoked,
                ),
            )
            if saved.rowcount != 1:
                raise ValueError("同一授权不能更换 ID")
        except sqlite3.IntegrityError as exc:
            raise ValueError("授权约束冲突") from exc
