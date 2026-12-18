"""One durable alert coordinator and independently leased diagnosis workers per lab."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import FastAPI
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from opspilot.api import diagnostic_app
from opspilot.diagnosis.investigate import finish, investigate, offline
from opspilot.diagnosis.lab import load
from opspilot.diagnosis.replay import Phase, Replay, Report, Snapshot, Window
from opspilot.notifications.dispatch import Delivery, Notice, Notifications, Transport
from opspilot.queue import DiagnosisQueue, Job, LeaseLost
from opspilot.queue.worker import execute
from opspilot.runtime import CheckpointStore, State
from opspilot.runtime.loop import Model
from opspilot.sessions import Identity
from opspilot.sessions.storage import Base, Conversation, Diagnosis

from . import Alert, Investigation, Key, Lifecycle, Rule, Severity
from .webhook import install

LOG = logging.getLogger(__name__)
RULES: dict[tuple[str, str, Severity], Rule] = {
    ("orders", kind, level): Rule("latency", kind in ("pool", "sql"))
    for kind in ("latency", "pool", "sql", "downstream")
    for level in ("warning", "critical")
}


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
    windows: dict[str, Replay] = Field(default_factory=dict)
    notices: list[Notice] = Field(default_factory=list)
    dirty: list[str] = Field(default_factory=list)
    archived: set[str] = Field(default_factory=set)


def event_id(key: Key) -> str:
    return json.dumps([key[0], key[1], key[2].isoformat()], separators=(",", ":"))


def utc() -> datetime:
    return datetime.now(UTC)


class Pipeline:
    def __init__(
        self,
        engine: Engine,
        transport: Transport,
        *,
        base_url: str,
        subject: str,
        lifecycle: Lifecycle | None = None,
        queue: DiagnosisQueue | None = None,
        clock: Callable[[], datetime] = utc,
        loader: Callable[[Window], Awaitable[Snapshot]] = load,
        model: Model = offline,
    ):
        self.engine = engine
        self.clock = clock
        self.subject = subject
        self.loader = loader
        self.model = model
        self.queue = queue or DiagnosisQueue(engine)
        self.life = lifecycle or Lifecycle(RULES)
        self.notify = Notifications(engine, transport, base_url)
        self.worker = uuid4().hex
        self.lock = asyncio.Lock()
        self.ready = asyncio.Event()
        self.tasks: set[asyncio.Task[None]] = set()
        self._reload_required = False
        self._restore()

    def _restore(self) -> None:
        with Session(self.engine) as db:
            row = db.get(Coordinator, 1)
            self.saved = Saved.model_validate_json(row.payload) if row else Saved()
        for job in self.saved.jobs:
            job.events = {a.key: a for a in self.saved.members[job.id]}
        self.life.investigations = {job.id: job for job in self.saved.jobs}
        self.life.received = {alert.key: alert for alert, _ in self.saved.alerts}
        self.life.owners = {alert.key: key for alert, key in self.saved.alerts}
        self.life.resolutions = dict(self.saved.resolved)

    @asynccontextmanager
    async def _coordinating(self) -> AsyncIterator[None]:
        async with self.lock:
            # An operation can commit several transactions. If interrupted, resume from
            # the last successful commit, even when the database was down at failure.
            if self._reload_required:
                self._restore()
            self._reload_required = True
            yield
            self._reload_required = False

    def _save(self, db: Session) -> None:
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

    def _mark(self, db: Session, key: str, action: str) -> None:
        stamp = self.clock().isoformat()
        db.add(Timeline(at=stamp, diagnosis_id=key, action=action))
        print(stamp, key[:8], action, flush=True)

    def _notice(self, job: Investigation, phase: str) -> None:
        incident = self.saved.windows[job.id].incident
        self.ready.set()
        self.saved.notices.append(
            Notice.model_validate(
                {
                    "diagnosis_id": job.id,
                    "phase": phase,
                    "severity": job.severity,
                    "window": Window(start=incident.start, end=incident.end),
                }
            )
        )

    async def receive(self, alerts: list[Alert]) -> None:
        async with self._coordinating():
            await self._reconcile()
            self._accept(alerts)
            self._sync_queue()

    def _accept(self, alerts: list[Alert]) -> None:
        now = self.clock()
        known = set(self.life.investigations)
        active_before = self.life.active_diagnoses() if alerts else set()
        decisions = self.life.receive(alerts, now)
        if not alerts and not decisions:
            return
        with Session(self.engine) as db, db.begin():
            for key, job in self.life.investigations.items():
                if key in known:
                    continue
                # Fix the window at first receipt, never at delayed queue admission.
                end = now
                start = min(now - timedelta(seconds=30), max(job.anchor, now - timedelta(hours=1)))
                self.saved.windows[key] = Replay(
                    baseline=Snapshot.model_validate(
                        {"start": start - (end - start), "end": start}
                    ),
                    incident=Snapshot.model_validate({"start": start, "end": end}),
                )
                self._mark(db, key, "firing")
            affected = {}
            for d in decisions:
                key = d.diagnosis_id
                job = self.life.investigations[key]
                self._mark(db, key, d.action)
                if d.action in ("enqueue", "update", "cancel") and key not in self.saved.dirty:
                    self.saved.dirty.append(key)
                if d.action in ("recover", "reuse", "supplement"):
                    affected[key] = job
            if affected:
                # Resolve the entire batch before updating cards, including out-of-order events.
                active_after = self.life.active_diagnoses()
                changed = active_before ^ active_after
                for key, job in affected.items():
                    if key in changed and job.phase in ("running", "completed"):
                        self._notice(job, "reactivated" if key in active_after else "recovered")
            self._save(db)

    def _sync_queue(self) -> None:
        if not self.saved.dirty:
            return
        for key in self.saved.dirty:
            job = self.life.investigations[key]
            active = [event_id(k) for k in job.events if k not in self.life.resolutions]
            severe = job.severity == "critical"
            if active:
                self.queue.enqueue(key, active, severe=severe)
            try:
                self.queue.update_queued(key, active, severe=severe)
            except KeyError:
                if job.phase != "cancelled":
                    raise
        self.saved.dirty.clear()
        with Session(self.engine) as db, db.begin():
            self._save(db)

    def _started(self, job: Investigation, db: Session) -> None:
        pair = self.saved.windows[job.id]
        self.life.started(job.id, pair.incident.start, pair.incident.end)
        db.add(Conversation(id=job.id, subject=self.subject, service=job.service))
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
        self._mark(db, job.id, "started")
        self._notice(job, "started")

    async def _run(self, claimed: Job) -> None:
        key = claimed.diagnosis_id
        pair = self.saved.windows[key]
        first = True

        async def source(phase: Phase) -> Snapshot:
            nonlocal first
            if first:
                first = False
                with Session(self.engine) as db, db.begin():
                    self._mark(db, key, "collect")
            row = pair.baseline if phase == "baseline" else pair.incident
            return await self.loader(Window(start=row.start, end=row.end))

        async def diagnose(store: CheckpointStore) -> Report:
            return await investigate(
                pair, diagnosis_id=key, store=store, loader=source, model=self.model
            )

        try:
            await execute(self.queue, claimed, diagnose)
        except LeaseLost:
            LOG.warning("Lease lost for %s", key)

    async def _reconcile(self) -> None:
        for task in list(self.tasks):
            if task.done():
                self.tasks.remove(task)
                task.result()
        for item in self.queue.jobs("running", "completed", "handoff"):
            key = item.diagnosis_id
            if key in self.saved.archived or key not in self.life.investigations:
                continue
            job = self.life.investigations[key]
            if item.status == "running" and job.phase == "running":
                continue
            with Session(self.engine) as db, db.begin():
                if item.handoff_reason == "queue_timeout":
                    job.phase = "cancelled"
                    self._notice(job, "queue_timeout")
                    self._mark(db, key, "queue_timeout")
                else:
                    if job.phase == "queued":
                        self._started(job, db)
                        db.flush()
                    if item.status == "running":
                        self._save(db)
                        continue
                    report = await self._report(item)
                    record = db.get(Diagnosis, key)
                    if record is None:
                        raise RuntimeError("missing diagnosis")
                    record.report = report.model_dump_json()
                    self.life.completed(key, self.clock())
                    self._mark(db, key, "report:" + report.outcome)
                    self._notice(job, "finished")
                if item.status == "handoff":
                    self._mark(db, key, "handoff")
                self.saved.archived.add(key)
                self._save(db)

    async def _report(self, item: Job) -> Report:
        if item.report:
            return Report.model_validate(item.report)
        reason = item.handoff_reason or "unavailable"
        if item.runtime_checkpoint:
            state = State.model_validate_json(item.runtime_checkpoint)
            state.stop_reason = (
                "deadline_exceeded" if reason in ("deadline", "time_exhausted") else reason
            )
            return await finish(self.saved.windows[item.diagnosis_id], state, live=True)
        return Report(
            diagnosis_id=item.diagnosis_id,
            execution_status="timeout" if reason in ("deadline", "time_exhausted") else "failed",
            stop_reason=reason,
            outcome="调查失败",
            evidence=[],
            gaps=["调查中断，请人工复核检查点"],
            summary="调查中断，请人工复核已保存证据。",
        )

    async def tick(self) -> None:
        async with self._coordinating():
            self._accept([])
            self._sync_queue()
            await self._reconcile()
            while len(self.tasks) < self.queue.settings.concurrency:
                item = self.queue.claim(self.worker)
                if item is None:
                    break
                job = self.life.investigations[item.diagnosis_id]
                with Session(self.engine) as db, db.begin():
                    if job.phase == "queued":
                        self._started(job, db)
                    else:
                        self._mark(db, job.id, "takeover")
                    self._save(db)
                self.tasks.add(asyncio.create_task(self._run(item)))

    async def deliver(self) -> None:
        with Session(self.engine) as db:
            pending = list(db.scalars(select(Delivery.diagnosis_id).where(Delivery.pending)))
        for key in pending:
            if await asyncio.to_thread(self.notify.retry, key):
                with Session(self.engine) as db, db.begin():
                    self._mark(db, key, "notification:retry")
        while True:
            async with self._coordinating():
                if not self.saved.notices:
                    return
                notice = self.saved.notices[0]
            sent = await asyncio.to_thread(self.notify.publish, notice)
            async with self._coordinating():
                self.saved.notices.pop(0)
                with Session(self.engine) as db, db.begin():
                    self._mark(
                        db,
                        notice.diagnosis_id,
                        "notification:" + notice.phase if sent else "pending:" + notice.phase,
                    )
                    self._save(db)

    async def serve(self) -> None:
        async def poll(operation: Callable[[], Awaitable[None]], delay: float) -> None:
            while True:
                await operation()
                if operation == self.deliver:
                    try:
                        await asyncio.wait_for(self.ready.wait(), timeout=delay)
                    except TimeoutError:
                        continue
                    self.ready.clear()
                else:
                    await asyncio.sleep(delay)

        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(poll(self.tick, 0.25))
                group.create_task(poll(self.deliver, 1))
        finally:
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)


def create_app(pipeline: Pipeline, token: str, identities: Mapping[str, Identity]) -> FastAPI:
    app = diagnostic_app(
        pipeline.engine, identities, live_lab=True, model=pipeline.model, loader=pipeline.loader
    )
    install(
        app,
        source="lab-alertmanager",
        token=token,
        routes={"orders": "orders-oncall"},
        receive=pipeline.receive,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with asyncio.TaskGroup() as group:
            service = group.create_task(pipeline.serve())
            yield
            service.cancel()

    app.router.lifespan_context = lifespan
    return app
