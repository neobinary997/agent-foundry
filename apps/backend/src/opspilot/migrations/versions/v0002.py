"""Index requests waiting for a report without changing legacy JSON."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.create_index(
        "ix_diagnoses_pending",
        "diagnoses",
        ["subject", "id"],
        postgresql_where=sa.text("report IS NULL"),
        sqlite_where=sa.text("report IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_diagnoses_pending", table_name="diagnoses")
