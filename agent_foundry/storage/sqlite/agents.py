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
            PRIMARY KEY (agent_id, version)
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
        if draft.resources:
            raise NotImplementedError("SQLite 尚未接入版本资源绑定")
        if self.get_agent(draft.agent_id) is None:
            raise ValueError("Agent 不存在")
        connection = self._transaction.connection
        latest = connection.execute(
            "SELECT MAX(version) FROM agent_versions WHERE agent_id = ?", (draft.agent_id,)
        ).fetchone()[0]
        if draft.version != (latest + 1 if latest is not None else 1):
            raise ValueError("草稿修订不连续")
        connection.execute(
            """INSERT INTO agent_versions (agent_id, version, instructions, engine)
            VALUES (?, ?, ?, ?)""",
            (draft.agent_id, draft.version, draft.instructions, draft.engine),
        )

    def get_agent(self, agent_id: str) -> Agent | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM agents WHERE agent_id = ?", (agent_id,)
        ).fetchone()
        if row is None:
            return None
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
        return Draft(row["agent_id"], row["version"], row["instructions"], row["engine"])
