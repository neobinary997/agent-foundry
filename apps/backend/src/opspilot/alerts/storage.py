"""Persist alert state, diagnosis records and timeline entries."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from pydantic import BaseModel, Field, TypeAdapter
from sqlalchemy import Engine, Index, func, or_, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from opspilot.evidence.models import Replay, Report
from opspilot.infrastructure import log_event
from opspilot.notifications.dispatch import Notice
from opspilot.runtime import Limits
from opspilot.runtime.state import DEFAULT_LIMITS
from opspilot.storage import Base, Conversation, Diagnosis

from .lifecycle import Alert, Investigation, Key, Lifecycle


class LegacyCoordinator(Base):
    __tablename__ = "alert_coordinator"
    id: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[str]


class Coordinator(Base):
    __tablename__ = "alert_investigations"
    sequence: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    scope: Mapped[str]
    phase: Mapped[str] = mapped_column(index=True)
    finished: Mapped[float | None] = mapped_column(index=True)
    payload: Mapped[str]
    window: Mapped[str]
    budget: Mapped[str]
    __table_args__ = (Index("ix_alert_scope_phase", "scope", "phase"),)


class EventRow(Base):
    __tablename__ = "alert_events"
    key: Mapped[str] = mapped_column(primary_key=True)
    owner: Mapped[str | None] = mapped_column(index=True)
    payload: Mapped[str | None]
    resolved: Mapped[str | None]


class Member(Base):
    __tablename__ = "alert_members"
    investigation: Mapped[str] = mapped_column(primary_key=True)
    event: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int]
    payload: Mapped[str]


class Intent(Base):
    __tablename__ = "alert_schedule"
    sequence: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)


class PendingNotice(Base):
    __table_args__ = ({"sqlite_autoincrement": True},)
    __tablename__ = "alert_notices"
    sequence: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[str]


JOB = TypeAdapter(Investigation)
KEY = TypeAdapter(Key)
ACTIVE = ("aggregating", "queued", "running")


class Timeline(Base):
    __tablename__ = "alert_timeline"
    sequence: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str]
    diagnosis_id: Mapped[str]
    action: Mapped[str]


class Saved(BaseModel):
    jobs: list[Investigation] = Field(default_factory=list)
    members: dict[str, list[Alert]] = Field(default_factory=dict)
    alerts: list[tuple[Alert, str]] = Field(default_factory=list)
    resolved: list[tuple[Key, datetime]] = Field(default_factory=list)
    budgets: dict[str, Limits] = Field(default_factory=dict)
    windows: dict[str, Replay] = Field(default_factory=dict)
    notices: list[Notice] = Field(default_factory=list)
    dirty: list[str] = Field(default_factory=list)
    archived: set[str] = Field(default_factory=set)


def event_id(key: Key) -> str:
    return json.dumps([key[0], key[1], key[2].isoformat()], separators=(",", ":"))


class Journal:
    def __init__(
        self, engine: Engine, clock: Callable[[], datetime], life: Lifecycle, subject: str
    ):
        self.engine = engine
        self.clock = clock
        self.life = life
        self.subject = subject
        self.saved = Saved()

    @contextmanager
    def change(
        self, *, alerts: list[Alert] | None = None, key: str | None = None
    ) -> Iterator[Session]:
        with Session(self.engine) as db, db.begin():
            if db.get_bind().dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            scopes = {a.target.key if a.target else a.service for a in alerts or []}
            if key:
                scopes.add(
                    db.scalars(select(Coordinator.scope).where(Coordinator.key == key)).one()
                )
            elif not scopes:
                scopes.update(
                    db.scalars(select(Coordinator.scope).where(Coordinator.phase == "aggregating"))
                )
            if db.get_bind().dialect.name == "postgresql":
                for scope in sorted(scopes):
                    db.execute(select(func.pg_advisory_xact_lock(4521, func.hashtext(scope))))
            ids = {event_id(a.key) for a in alerts or []}
            if key:
                condition = Coordinator.key == key
            elif alerts:
                owners = select(EventRow.owner).where(EventRow.key.in_(ids))
                condition = or_(
                    Coordinator.key.in_(owners),
                    Coordinator.scope.in_(scopes)
                    & or_(
                        Coordinator.phase.in_(ACTIVE),
                        Coordinator.finished > (self.clock() - self.life.cooldown).timestamp(),
                    ),
                )
            else:
                condition = Coordinator.scope.in_(scopes) & (Coordinator.phase == "aggregating")
            rows = list(
                db.scalars(select(Coordinator).where(condition).order_by(Coordinator.sequence))
            )
            self.saved = Saved()
            life = self.life
            life.investigations = {}
            life.owners = {}
            life.received = {}
            life.resolutions = {}
            for row in rows:
                job = JOB.validate_json(row.payload)
                life.investigations[row.key] = job
                self.saved.windows[row.key] = Replay.model_validate_json(row.window)
                self.saved.budgets[row.key] = Limits.model_validate_json(row.budget)
            keys = list(life.investigations)
            for member in db.scalars(
                select(Member).where(Member.investigation.in_(keys)).order_by(Member.position)
            ):
                event = Alert.model_validate_json(member.payload)
                life.investigations[member.investigation].events[event.key] = event
                ids.add(member.event)
            for item in db.scalars(
                select(EventRow).where(or_(EventRow.owner.in_(keys), EventRow.key.in_(ids)))
            ):
                k = KEY.validate_json(item.key)
                if item.resolved:
                    life.resolutions[k] = datetime.fromisoformat(item.resolved)
                if item.owner in life.investigations and item.payload and item.owner:
                    life.received[k] = Alert.model_validate_json(item.payload)
                    life.owners[k] = item.owner
            self.before = {j.id: encode(j) for j in life.investigations.values()}
            self.events_before = dict(life.received)
            self.resolved_before = dict(life.resolutions)
            self.owner_before = dict(life.owners)
            yield db

    def save(self, db: Session) -> None:
        life = self.life
        changed = {
            k
            for k in life.received.keys() | life.resolutions.keys()
            if self.events_before.get(k) != life.received.get(k)
            or self.resolved_before.get(k) != life.resolutions.get(k)
            or self.owner_before.get(k) != life.owners.get(k)
        }
        owners = {life.owners.get(k) for k in changed}
        for job in life.investigations.values():
            if job.id in owners or self.before.get(job.id) != encode(job):
                persist_job(db, job, self.saved)
        for k in changed:
            alert = life.received.get(k)
            resolved = life.resolutions.get(k)
            db.merge(
                EventRow(
                    key=event_id(k),
                    owner=life.owners.get(k),
                    payload=alert.model_dump_json() if alert else None,
                    resolved=resolved.isoformat() if resolved else None,
                )
            )
        for key in self.saved.dirty:
            if not db.scalar(select(Intent).where(Intent.key == key)):
                db.add(Intent(key=key))
        db.add_all(PendingNotice(payload=n.model_dump_json()) for n in self.saved.notices)

    def active(self) -> dict[str, Replay]:
        with Session(self.engine) as db:
            return {
                k: Replay.model_validate_json(v)
                for k, v in db.execute(
                    select(Coordinator.key, Coordinator.window).where(
                        Coordinator.phase.in_(("queued", "running"))
                    )
                )
            }

    def next_notice(self) -> tuple[int, Notice] | None:
        with Session(self.engine) as db:
            row = db.scalar(select(PendingNotice).order_by(PendingNotice.sequence).limit(1))
            return (row.sequence, Notice.model_validate_json(row.payload)) if row else None

    def mark(self, db: Session, key: str, action: str) -> None:
        stamp = self.clock().isoformat()
        db.add(Timeline(at=stamp, diagnosis_id=key, action=action))
        window = self.saved.windows.get(key)
        if not window:
            window = Replay.model_validate_json(
                db.scalars(select(Coordinator.window).where(Coordinator.key == key)).one()
            )
        log_event(key, action.split(":")[0], service=window.target.service)

    def record(self, key: str, action: str) -> None:
        with Session(self.engine) as db, db.begin():
            self.mark(db, key, action)

    def start(self, db: Session, job: Investigation, pair: Replay) -> None:
        db.add(Conversation(id=job.id, subject=self.subject, service=pair.target.key))
        db.flush()
        db.add(
            Diagnosis(
                id=job.id,
                session_id=job.id,
                parent_id=job.parent_id,
                subject=self.subject,
                request_id=job.id,
                entry="alertmanager",
                event_id=event_id(next(iter(job.events))),
                pair=pair.model_dump_json(),
            )
        )
        self.mark(db, job.id, "started")

    def archive(self, db: Session, key: str, report: Report) -> None:
        record = db.get(Diagnosis, key)
        if record is None:
            raise RuntimeError("missing diagnosis")
        record.report = report.model_dump_json()
        self.mark(db, key, "report:" + report.outcome)


def encode(job: Investigation) -> str:
    return JOB.dump_json(job, exclude={"events"}).decode()


def persist_job(db: Session, job: Investigation, saved: Saved) -> None:
    row = db.scalar(select(Coordinator).where(Coordinator.key == job.id))
    if row is None:
        row = Coordinator(key=job.id)
        db.add(row)
    pair = saved.windows[job.id]
    row.scope = pair.target.key
    row.phase = job.phase
    row.finished = job.finished.timestamp() if job.finished else None
    row.payload = encode(job)
    row.window = pair.model_dump_json()
    row.budget = saved.budgets.get(job.id, DEFAULT_LIMITS).model_dump_json()
    for index, alert in enumerate(job.events.values()):
        db.merge(
            Member(
                investigation=job.id,
                event=event_id(alert.key),
                position=index,
                payload=alert.model_dump_json(),
            )
        )


def import_snapshot(db: Session, saved: Saved) -> None:
    ids = {job.id for job in saved.jobs}
    if (
        len(ids) != len(saved.jobs)
        or any(owner not in ids for _, owner in saved.alerts)
        or not set(saved.dirty) <= ids
    ):
        raise ValueError("orphaned legacy alert")
    for job in saved.jobs:
        job.events = {a.key: a for a in saved.members[job.id]}
        persist_job(db, job, saved)
    resolved = dict(saved.resolved)
    for alert, owner in saved.alerts:
        at = resolved.pop(alert.key, None)
        db.add(
            EventRow(
                key=event_id(alert.key),
                owner=owner,
                payload=alert.model_dump_json(),
                resolved=at.isoformat() if at else None,
            )
        )
    db.add_all(EventRow(key=event_id(k), resolved=v.isoformat()) for k, v in resolved.items())
    db.add_all(Intent(key=k) for k in saved.dirty)
    db.add_all(PendingNotice(payload=n.model_dump_json()) for n in saved.notices)
    db.flush()
