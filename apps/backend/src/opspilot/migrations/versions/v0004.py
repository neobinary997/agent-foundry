"""Preserve existing cards and make pending deliveries immediately eligible."""

import sqlalchemy as sa
from alembic import op
from opspilot.notifications.dispatch import Delivery, DeliverySchedule

revision = "0004"
down_revision = "0003"
TABLE = DeliverySchedule.metadata.tables[DeliverySchedule.__tablename__]


def upgrade() -> None:
    conn = op.get_bind()
    TABLE.create(conn, checkfirst=True)
    missing = sa.select(Delivery.diagnosis_id).where(
        ~sa.exists().where(DeliverySchedule.diagnosis_id == Delivery.diagnosis_id)
    )
    conn.execute(TABLE.insert().from_select(["diagnosis_id"], missing, include_defaults=False))


def downgrade() -> None:
    conn = op.get_bind()
    changed = sa.select(TABLE).where((TABLE.c.version > 0) | (TABLE.c.attempts > 0))
    if conn.execute(changed.limit(1)).first():
        raise RuntimeError("Restore backup to preserve notification delivery history")
    TABLE.drop(conn)
