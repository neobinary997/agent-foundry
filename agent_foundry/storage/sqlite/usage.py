import sqlite3
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from agent_foundry.framework.interfaces.runtime import (
    ModelUsage,
    UsageCost,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.framework.interfaces.usage import UsageRecord

if TYPE_CHECKING:
    from .storage import _Transaction


USAGE_SCHEMA = {
    "usage_records": """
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
            cost_currency TEXT,
            UNIQUE (run_id, source, source_record_id),
            CHECK ((cost_amount IS NULL) = (cost_currency IS NULL))
        )
    """,
}


def _record(row: sqlite3.Row) -> UsageRecord:
    source = UsageSource(row["source"])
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
            UsageGranularity(row["granularity"]),
            row["input_tokens"],
            row["output_tokens"],
            row["call_count"],
            cost,
        ),
        UUID(row["usage_id"]),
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
            """INSERT INTO usage_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(record.usage_id),
                record.run_id,
                record.source,
                str(record.source_record_id),
                record.provider,
                record.model,
                usage.granularity,
                usage.input_tokens,
                usage.output_tokens,
                usage.call_count,
                str(usage.cost.amount) if usage.cost else None,
                usage.cost.currency if usage.cost else None,
            ),
        )
