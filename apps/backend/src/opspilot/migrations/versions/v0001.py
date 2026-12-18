"""Adopt a matching unversioned installation or initialize empty storage."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.schema import SchemaItem

revision = "0001"
down_revision = None


def upgrade() -> None:
    conn = op.get_bind()
    schema = conn.get_execution_options().get("schema_translate_map", {}).get(None)
    inspector = sa.inspect(conn)
    existing = set(inspector.get_table_names(schema=schema))

    def create(name: str, *parts: SchemaItem) -> None:
        if name not in existing:
            op.create_table(name, *parts)
            return
        columns = {c["name"]: c for c in inspector.get_columns(name, schema=schema)}
        expected = sa.Table(name, sa.MetaData(), *parts)
        if set(columns) != set(expected.columns.keys()) or any(
            columns[col.name]["nullable"] != col.nullable
            or not isinstance(columns[col.name]["type"], type(col.type))
            for col in expected.columns
        ):
            raise RuntimeError("Unexpected baseline columns in " + name)
        primary = inspector.get_pk_constraint(name, schema=schema)["constrained_columns"]
        unique = {
            tuple(item["column_names"])
            for item in inspector.get_unique_constraints(name, schema=schema)
        }
        if primary != list(expected.primary_key.columns.keys()) or any(
            tuple(constraint.columns.keys()) not in unique
            for constraint in expected.constraints
            if isinstance(constraint, sa.UniqueConstraint)
        ):
            raise RuntimeError("Unexpected baseline keys in " + name)

    create(
        "alert_coordinator",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payload", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    create(
        "alert_timeline",
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.Column("diagnosis_id", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("sequence"),
    )
    create(
        "conversations",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("service", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    create(
        "diagnosis_budgets",
        sa.Column("diagnosis_id", sa.String(), nullable=False),
        sa.Column("limits", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("diagnosis_id"),
    )
    create(
        "diagnosis_checkpoints",
        sa.Column("diagnosis_id", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("diagnosis_id"),
    )
    create(
        "notification_deliveries",
        sa.Column("diagnosis_id", sa.String(), nullable=False),
        sa.Column("initial", sa.String(), nullable=False),
        sa.Column("phase", sa.String(), nullable=False),
        sa.Column("recovered", sa.Boolean(), nullable=False),
        sa.Column("message_id", sa.String(), nullable=True),
        sa.Column("pending", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("diagnosis_id"),
    )
    create(
        "diagnoses",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("parent_id", sa.String(), nullable=True),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("entry", sa.String(), nullable=False),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("pair", sa.String(), nullable=False),
        sa.Column("report", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["diagnoses.id"],
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["conversations.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("subject", "request_id"),
    )
    create(
        "questions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("diagnosis_id", sa.String(), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["diagnosis_id"],
            ["diagnoses.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("diagnosis_id", "request_id"),
    )
    create(
        "diagnosis_queue",
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("diagnosis_id", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("sequence"),
        sa.UniqueConstraint("diagnosis_id"),
    )
    if "diagnosis_queue" not in existing:
        op.create_index(
            op.f("ix_diagnosis_queue_status"), "diagnosis_queue", ["status"], unique=False
        )


def downgrade() -> None:
    raise RuntimeError("Restore the pre-baseline backup instead of dropping business tables")
