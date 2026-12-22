import sqlite3
from typing import TYPE_CHECKING

from agent_foundry.framework.interfaces.agents import Agent, BotBinding, Draft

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
    "bot_bindings": """
        CREATE TABLE bot_bindings (
            scope TEXT NOT NULL,
            bot_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            PRIMARY KEY (scope, bot_id),
            FOREIGN KEY (agent_id, version) REFERENCES agent_versions(agent_id, version)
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

    def get_bot_binding(self, scope: str, bot_id: str) -> BotBinding | None:
        row = self._transaction.connection.execute(
            "SELECT agent_id, version FROM bot_bindings WHERE scope = ? AND bot_id = ?",
            (scope, bot_id),
        ).fetchone()
        return BotBinding(row["agent_id"], row["version"]) if row is not None else None

    def save_bot_binding(self, scope: str, bot_id: str, binding: BotBinding) -> None:
        if self.get_draft(binding.agent_id, binding.version) is None:
            raise ValueError("草稿修订不存在")
        self._transaction.connection.execute(
            """INSERT INTO bot_bindings (scope, bot_id, agent_id, version)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (scope, bot_id) DO UPDATE SET
            agent_id = excluded.agent_id, version = excluded.version""",
            (scope, bot_id, binding.agent_id, binding.version),
        )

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

    def list_draft_versions(self, agent_id: str) -> tuple[int, ...]:
        rows = self._transaction.connection.execute(
            "SELECT version FROM agent_versions WHERE agent_id = ? ORDER BY version", (agent_id,)
        )
        return tuple(row["version"] for row in rows)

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
