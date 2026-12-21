import sqlite3
from typing import TYPE_CHECKING

from agent_foundry.framework.interfaces.agents import Agent, Draft

if TYPE_CHECKING:
    from .storage import _Transaction


AGENT_SCHEMA = {
    "agents": """
        CREATE TABLE agents (
            agent_id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL,
            enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
            active_plan_id TEXT,
            current_release_seq INTEGER
        )
    """,
    "agent_versions": """
        CREATE TABLE agent_versions (
            agent_id TEXT NOT NULL REFERENCES agents(agent_id),
            version INTEGER NOT NULL CHECK (version > 0),
            instructions TEXT,
            engine TEXT,
            application_revision TEXT,
            PRIMARY KEY (agent_id, version)
        )
    """,
    "agent_resources": """
        CREATE TABLE agent_resources (
            agent_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            resource_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            PRIMARY KEY (agent_id, version, resource_id),
            FOREIGN KEY (agent_id, version) REFERENCES agent_versions(agent_id, version),
            FOREIGN KEY (resource_id, revision) REFERENCES resource_versions(resource_id, revision)
        )
    """,
}


class SQLiteAgents:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction

    def insert_agent(self, agent: Agent) -> None:
        if agent.active_plan_id is not None or agent.current_release_seq is not None:
            raise ValueError("创建 Agent 时不能引用方案或发布")
        if self.get_agent(agent.agent_id) is not None:
            raise ValueError("Agent ID 重复")
        self._transaction.connection.execute(
            """INSERT INTO agents
            (agent_id, name, enabled, active_plan_id, current_release_seq)
            VALUES (?, ?, ?, ?, ?)""",
            (
                agent.agent_id,
                agent.name,
                agent.enabled,
                agent.active_plan_id,
                agent.current_release_seq,
            ),
        )

    def append_draft(self, draft: Draft) -> None:
        if self.get_agent(draft.agent_id) is None:
            raise ValueError("Agent 不存在")
        connection = self._transaction.connection
        latest = connection.execute(
            "SELECT MAX(version) FROM agent_versions WHERE agent_id = ?", (draft.agent_id,)
        ).fetchone()[0]
        if draft.version != (latest + 1 if latest is not None else 1):
            raise ValueError("草稿修订不连续")
        draft.validate_resources()
        for resource_id, revision in draft.resources:
            exists = connection.execute(
                "SELECT 1 FROM resource_versions WHERE resource_id = ? AND revision = ?",
                (resource_id, revision),
            ).fetchone()
            if exists is None:
                raise ValueError("资源修订不存在")
        connection.execute(
            """INSERT INTO agent_versions
            (agent_id, version, instructions, engine, application_revision)
            VALUES (?, ?, ?, ?, ?)""",
            (
                draft.agent_id,
                draft.version,
                draft.instructions,
                draft.engine,
                draft.application_revision,
            ),
        )
        connection.executemany(
            """INSERT INTO agent_resources (agent_id, version, resource_id, revision)
            VALUES (?, ?, ?, ?)""",
            (
                (draft.agent_id, draft.version, resource_id, revision)
                for resource_id, revision in draft.resources
            ),
        )

    def get_agent(self, agent_id: str) -> Agent | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM agents WHERE agent_id = ?", (agent_id,)
        ).fetchone()
        return self._agent(row) if row is not None else None

    def list_agents(self) -> tuple[Agent, ...]:
        rows = self._transaction.connection.execute("SELECT * FROM agents")
        return tuple(self._agent(row) for row in rows)

    @staticmethod
    def _agent(row: sqlite3.Row) -> Agent:
        return Agent(
            row["agent_id"],
            row["name"],
            bool(row["enabled"]),
            row["active_plan_id"],
            row["current_release_seq"],
        )

    def get_draft(self, agent_id: str, version: int) -> Draft | None:
        connection = self._transaction.connection
        # 超出 SQLite 有符号整数范围的修订不可能存在，也不能作为参数绑定。
        if not 1 <= version < 2**63:
            return None
        row = connection.execute(
            "SELECT * FROM agent_versions WHERE agent_id = ? AND version = ?", (agent_id, version)
        ).fetchone()
        if row is None:
            return None
        bindings = connection.execute(
            """SELECT resource_id, revision FROM agent_resources
            WHERE agent_id = ? AND version = ? ORDER BY rowid""",
            (agent_id, version),
        ).fetchall()
        return Draft(
            row["agent_id"],
            row["version"],
            row["instructions"],
            row["engine"],
            tuple((binding["resource_id"], binding["revision"]) for binding in bindings),
            row["application_revision"],
        )
