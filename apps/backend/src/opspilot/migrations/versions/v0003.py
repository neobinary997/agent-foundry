"""Split the legacy snapshot. Retain it until operators finish reconciliation."""

from alembic import op
from opspilot.alerts.storage import (
    Coordinator,
    EventRow,
    Intent,
    LegacyCoordinator,
    Member,
    PendingNotice,
    Saved,
    import_snapshot,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

revision = "0003"
down_revision = "0002"
TABLES = tuple(
    Coordinator.metadata.tables[m.__tablename__]
    for m in (Coordinator, EventRow, Member, Intent, PendingNotice)
)


def upgrade() -> None:
    conn = op.get_bind()
    for model in TABLES:
        model.create(conn, checkfirst=True)
    with Session(conn) as db, db.begin():
        legacy = db.get(LegacyCoordinator, 1)
        if legacy is None:
            return
        saved = Saved.model_validate_json(legacy.payload)
        import_snapshot(db, saved)
        expected = (
            len(saved.jobs),
            len({a.key for a, _ in saved.alerts} | {k for k, _ in saved.resolved}),
            sum(map(len, saved.members.values())),
            len(saved.dirty),
            len(saved.notices),
        )
        for model, count in zip(TABLES, expected, strict=True):
            if db.scalar(select(func.count()).select_from(model)) != count:
                raise RuntimeError("Legacy alert count mismatch")


def downgrade() -> None:
    conn = op.get_bind()
    for model in TABLES:
        if conn.execute(select(model).limit(1)).first():
            raise RuntimeError("Restore pre-upgrade backup to preserve alert history")
    for model in reversed(TABLES):
        model.drop(conn)
