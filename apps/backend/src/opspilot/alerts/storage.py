"""Persist alert state, diagnosis records and timeline entries."""

import json
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Mapped, Session, mapped_column

from opspilot.diagnosis.models import Replay, Report
from opspilot.notifications.dispatch import Notice
from opspilot.operations import log_event
from opspilot.runtime import Limits
from opspilot.storage import Base, Conversation, Diagnosis

from .lifecycle import Alert, Investigation, Key, Lifecycle


class Coordinator(Base):
    __tablename__ = "alert_coordinator"
    id: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[str]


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
        self.restore()

    def restore(self) -> None:
        with Session(self.engine) as db:
            row = db.get(Coordinator, 1)
            self.saved = Saved.model_validate_json(row.payload) if row else Saved()
        for job in self.saved.jobs:
            job.events = {a.key: a for a in self.saved.members[job.id]}
        self.life.investigations = {job.id: job for job in self.saved.jobs}
        self.life.received = {alert.key: alert for alert, _ in self.saved.alerts}
        self.life.owners = {alert.key: key for alert, key in self.saved.alerts}
        self.life.resolutions = dict(self.saved.resolved)

    def save(self, db: Session) -> None:
        # Event keys are tuples. Store associations as records rather than JSON object keys.
        self.saved.members = {
            j.id: list(j.events.values()) for j in self.life.investigations.values()
        }
        self.saved.jobs = [
            Investigation(**{**vars(j), "events": {}}) for j in self.life.investigations.values()
        ]
        self.saved.alerts = [(a, self.life.owners[k]) for k, a in self.life.received.items()]
        self.saved.resolved = list(self.life.resolutions.items())
        db.merge(Coordinator(id=1, payload=self.saved.model_dump_json()))

    def mark(self, db: Session, key: str, action: str) -> None:
        stamp = self.clock().isoformat()
        db.add(Timeline(at=stamp, diagnosis_id=key, action=action))
        log_event(key, action.split(":")[0], service=self.saved.windows[key].target.service)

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
