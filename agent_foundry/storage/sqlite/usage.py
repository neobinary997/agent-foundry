import sqlite3
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from agent_foundry.framework.interfaces.runtime import (
    ModelUsage,
    ResponseEvidence,
    UsageCost,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.framework.interfaces.usage import UsageRecord

if TYPE_CHECKING:
    from .storage import _Transaction


_USAGE_TABLE = """
        CREATE TABLE usage_records (
            usage_id TEXT PRIMARY KEY NOT NULL,
            run_id TEXT NOT NULL REFERENCES runs(run_id),
            source TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            provider TEXT,
            model TEXT,
            granularity TEXT NOT NULL,
            input_tokens INTEGER CHECK (input_tokens >= 0),
            output_tokens INTEGER CHECK (output_tokens >= 0),
            call_count INTEGER CHECK (call_count >= 0),
            cost_amount TEXT,
            cost_currency TEXT{extra_columns},
            UNIQUE (run_id, source, source_record_id),
            CHECK ((cost_amount IS NULL) = (cost_currency IS NULL))
        )
    """

EVIDENCE_COLUMNS = (
    "evidence TEXT NOT NULL DEFAULT 'unknown'",
    "usage_reported INTEGER NOT NULL DEFAULT 1",
)
# 保持与 SQLite 在表级约束前追加列后保存的建表语句一致。
PRE_EVIDENCE_SCHEMA = {"usage_records": _USAGE_TABLE.format(extra_columns="")}
USAGE_SCHEMA = {
    "usage_records": _USAGE_TABLE.format(extra_columns=", " + ", ".join(EVIDENCE_COLUMNS))
}


def _record(row: sqlite3.Row) -> UsageRecord:
    source = UsageSource(row["source"])
    granularity = UsageGranularity(row["granularity"])
    cost = (
        UsageCost(Decimal(row["cost_amount"]), row["cost_currency"])
        if row["cost_amount"] is not None
        else None
    )
    return UsageRecord(
        row["run_id"],
        source,
        UUID(row["source_record_id"]),
        row["provider"],
        row["model"],
        ModelUsage(
            source,
            granularity,
            row["input_tokens"],
            row["output_tokens"],
            row["call_count"],
            cost,
        )
        if row["usage_reported"]
        else None,
        UUID(row["usage_id"]),
        ResponseEvidence(row["evidence"]),
        granularity=granularity,
    )


class SQLiteUsage:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction

    def list_records(self, run_id: str) -> tuple[UsageRecord, ...]:
        rows = self._transaction.connection.execute(
            "SELECT * FROM usage_records WHERE run_id = ? ORDER BY rowid", (run_id,)
        )
        return tuple(_record(row) for row in rows)

    def append(self, record: UsageRecord) -> None:
        if not record.should_append_to(self.list_records(record.run_id)):
            return
        if self._transaction.connection.execute(
            "SELECT 1 FROM usage_records WHERE usage_id = ?", (str(record.usage_id),)
        ).fetchone():
            raise ValueError("用量 ID 重复")
        usage = record.usage
        self._transaction.connection.execute(
            """INSERT INTO usage_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(record.usage_id),
                record.run_id,
                record.source,
                str(record.source_record_id),
                record.provider,
                record.model,
                record.granularity,
                usage.input_tokens if usage else None,
                usage.output_tokens if usage else None,
                usage.call_count if usage else None,
                str(usage.cost.amount) if usage and usage.cost else None,
                usage.cost.currency if usage and usage.cost else None,
                record.evidence,
                usage is not None,
            ),
        )
