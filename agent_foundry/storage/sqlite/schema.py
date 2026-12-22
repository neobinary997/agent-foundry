import sqlite3

from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.authorization import CallContext, PrincipalKind

from .agents import AGENT_SCHEMA
from .audit import AUDIT_SCHEMA, append_event
from .channels import CHANNEL_SCHEMA
from .grants import GRANT_SCHEMA
from .resources import RESOURCE_SCHEMA
from .runs import RUN_SCHEMA
from .sessions import SESSION_SCHEMA
from .usage import EVIDENCE_COLUMNS, PRE_EVIDENCE_SCHEMA, USAGE_SCHEMA

_PRE_CHANNEL_SCHEMA = {
    name: sql.strip()
    for name, sql in (
        AUDIT_SCHEMA | RESOURCE_SCHEMA | AGENT_SCHEMA | GRANT_SCHEMA | SESSION_SCHEMA | RUN_SCHEMA
    ).items()
}
_PRE_USAGE_SCHEMA = _PRE_CHANNEL_SCHEMA | {
    name: sql.strip() for name, sql in CHANNEL_SCHEMA.items()
}
_PRE_EVIDENCE_SCHEMA = _PRE_USAGE_SCHEMA | {
    name: sql.strip() for name, sql in PRE_EVIDENCE_SCHEMA.items()
}
_SCHEMA = _PRE_USAGE_SCHEMA | {name: sql.strip() for name, sql in USAGE_SCHEMA.items()}


class SQLiteInitializationError(RuntimeError):
    """SQLite 结构或能力不满足启动契约。"""


def initialize(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    if not connection.execute("PRAGMA database_list").fetchone()[2]:
        raise SQLiteInitializationError("SQLite 持久审计需要本地数据库文件")
    if (
        connection.execute("PRAGMA foreign_keys").fetchone() != (1,)
        or connection.execute("PRAGMA journal_mode").fetchone()[0] in {"off", "memory"}
        or connection.execute("PRAGMA synchronous").fetchone()[0] == 0
    ):
        raise SQLiteInitializationError("SQLite 持久事务能力不足")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        # SQLite 自动创建的主键与唯一索引没有独立 DDL，对应约束由建表语句核对。
        schema = set(
            connection.execute("SELECT name, sql FROM sqlite_schema WHERE sql IS NOT NULL")
        )
        if not schema:
            for sql in _SCHEMA.values():
                connection.execute(sql)
        elif schema == _PRE_CHANNEL_SCHEMA.items():
            # 只升级完整的上版结构。保留草稿和原绑定，不从历史 bot_id 推断应用。
            for sql in (CHANNEL_SCHEMA | USAGE_SCHEMA).values():
                connection.execute(sql)
        elif schema == _PRE_USAGE_SCHEMA.items():
            for sql in USAGE_SCHEMA.values():
                connection.execute(sql)
        elif schema == _PRE_EVIDENCE_SCHEMA.items():
            for column in EVIDENCE_COLUMNS:
                connection.execute(f"ALTER TABLE usage_records ADD COLUMN {column}")
        elif schema != _SCHEMA.items():
            raise SQLiteInitializationError("SQLite 数据库结构不匹配")

        # 在初始化事务内试写并回滚，失败时连同新表一起撤销。
        probe = AuditEvent.query_decision(
            CallContext(PrincipalKind.SERVICE, "startup", "startup", frozenset(), "startup")
        )
        connection.execute("SAVEPOINT audit_probe")
        append_event(connection, probe)
        lookup = "SELECT 1 FROM audit_logs WHERE audit_id = ?"
        if connection.execute(lookup, (probe.audit_id,)).fetchone() is None:
            raise SQLiteInitializationError("SQLite 审计试写失败")
        connection.execute("ROLLBACK TO audit_probe")
        connection.execute("RELEASE audit_probe")
        if connection.execute(lookup, (probe.audit_id,)).fetchone() is not None:
            raise SQLiteInitializationError("SQLite 事务回滚失败")
