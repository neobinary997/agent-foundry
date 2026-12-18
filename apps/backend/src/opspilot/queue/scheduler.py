"""PostgreSQL-backed diagnosis admission and fenced worker writes."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, JsonValue, PositiveInt, model_validator
from sqlalchemy import JSON, Engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from opspilot.runtime import IncompatibleCheckpoint, Limits, State, restore_checkpoint
from opspilot.runtime.state import DEFAULT_LIMITS


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)
    limits: Limits = DEFAULT_LIMITS
    concurrency: PositiveInt = 3
    queue_seconds: PositiveInt = 120
    lease_seconds: PositiveInt = 30
    heartbeat_seconds: PositiveInt = 10

    @model_validator(mode="after")
    def validate_intervals(self) -> Self:
        if self.heartbeat_seconds >= self.lease_seconds:
            raise ValueError("heartbeat must be shorter than lease")
        return self


class LeaseLost(Exception):
    """Worker must stop without publishing any results."""


class BudgetExhausted(Exception):
    """No new tool calls are allowed."""


class Lease(BaseModel):
    model_config = ConfigDict(frozen=True)
    diagnosis_id: str
    worker: str
    version: int


class Progress(BaseModel):
    completed: tuple[str, ...]
    evidence: tuple[str, ...]
    validation: dict[str, JsonValue]
    pending: tuple[str, ...]


type Status = Literal["queued", "running", "cancelled", "completed", "handoff"]
TRANSITIONS: dict[str, set[Status]] = {
    "queued": {"running", "cancelled", "handoff"},
    "running": {"completed", "handoff"},
}


def guard(previous: str, target: Status) -> None:
    if target not in TRANSITIONS.get(previous, set()):
        raise ValueError(f"Invalid queue transition {previous} -> {target}")


class Job(BaseModel):
    format_version: Literal[1] = 1
    diagnosis_id: str
    events: dict[str, datetime | None]
    severe: bool
    manual: bool = False
    queued_at: datetime
    queue_deadline: datetime
    status: Status = "queued"
    deadline: datetime | None = None
    owner: Lease | None = None
    lease_until: datetime | None = None
    heartbeat_at: datetime | None = None
    accounted_at: datetime | None = None
    limits: Limits = DEFAULT_LIMITS
    remaining: timedelta = timedelta(seconds=DEFAULT_LIMITS.seconds)
    calls_left: int = DEFAULT_LIMITS.calls
    takeovers: int = 0
    progress: Progress | None = None
    runtime_checkpoint: str | None = None
    report: dict[str, JsonValue] | None = None
    handoff_reason: str | None = None

    def reject_checkpoint(self) -> None:
        self.transition("handoff")
        self.handoff_reason = "incompatible_checkpoint"

    def restore(self) -> State | None:
        return restore_checkpoint(self.runtime_checkpoint, self.diagnosis_id)

    def transition(self, target: Status) -> None:
        guard(self.status, target)
        self.status = target

    def charge(self, now: datetime) -> None:
        if self.accounted_at is not None:
            self.remaining = max(
                timedelta(), self.remaining - max(timedelta(), now - self.accounted_at)
            )
        self.accounted_at = now

    def expire(self, now: datetime) -> None:
        if self.status not in ("queued", "running"):
            return
        if self.status == "queued" and now >= self.queue_deadline:
            self.handoff_reason = "queue_timeout"
        elif self.status == "running":
            assert self.deadline and self.lease_until and self.accounted_at
            budget_end = self.accounted_at + self.remaining
            if now >= self.deadline:
                self.handoff_reason = "deadline"
            elif budget_end <= min(now, self.lease_until):
                self.charge(budget_end)
                self.handoff_reason = "time_exhausted"
            elif now >= self.lease_until:
                # A lost worker's lease wait is recovery time, not new investigation time.
                try:
                    self.restore()
                except IncompatibleCheckpoint:
                    self.reject_checkpoint()
                    return
                if self.takeovers >= 2:
                    self.handoff_reason = "takeover_limit"
                elif self.calls_left == 0:
                    self.handoff_reason = "calls_exhausted"
        if self.handoff_reason:
            self.transition("handoff")


class Base(DeclarativeBase):
    pass


metadata = Base.metadata


class Entry(Base):
    __tablename__ = "diagnosis_queue"
    sequence: Mapped[int] = mapped_column(primary_key=True)
    diagnosis_id: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(index=True)
    payload: Mapped[dict[str, JsonValue]] = mapped_column(JSON)

    def save(self, db: Session, job: Job) -> None:
        if self.status and job.status != self.status:
            guard(self.status, job.status)
        if (
            job.status == "handoff"
            and self.status != "handoff"
            and db.get_bind().dialect.name == "postgresql"
        ):
            db.execute(select(func.pg_notify("opspilot_handoff", job.diagnosis_id)))
        self.status = job.status
        self.payload = job.model_dump(mode="json")


class DiagnosisQueue:
    def __init__(
        self,
        engine: Engine,
        settings: Settings | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ):
        self.engine = engine
        self.settings = settings or Settings()
        self.clock = clock
        if clock is None and engine.dialect.name == "sqlite":
            self.clock = lambda: datetime.now(UTC)

    @contextmanager
    def _transaction(self, session: Session | None = None) -> Iterator[tuple[Session, datetime]]:
        if session is None:
            with Session(self.engine) as db, db.begin(), self._transaction(db) as tx:
                yield tx
        else:
            db = session
            # Serialise the count and assignment as a unit, even when no jobs exist.
            # Nothing outside short queue mutations runs under this transaction lock.
            if self.engine.dialect.name == "postgresql":
                db.execute(select(func.pg_advisory_xact_lock(11890211)))
            now = self.clock() if self.clock else db.scalar(select(func.clock_timestamp()))
            if now is None or now.tzinfo is None:
                raise ValueError("An aware clock is required")
            yield db, now.astimezone(UTC)

    @staticmethod
    def _get(db: Session, key: str) -> Entry:
        row = db.scalar(select(Entry).where(Entry.diagnosis_id == key).with_for_update())
        if row is None:
            raise KeyError(key)
        return row

    def enqueue(
        self,
        key: str,
        events: list[str],
        *,
        severe: bool = False,
        manual: bool = False,
        checkpoint: str | None = None,
        limits: Limits | None = None,
        session: Session | None = None,
    ) -> Job:
        if not events or not key:
            raise ValueError("Diagnosis and events are required")
        with self._transaction(session) as (db, now):
            existing = db.scalar(select(Entry).where(Entry.diagnosis_id == key))
            if existing is not None:
                current = Job.model_validate(existing.payload)
                current.expire(now)
                if current.status == "handoff":
                    existing.save(db, current)
                return current
            budget = limits or self.settings.limits
            job = Job(
                limits=budget,
                calls_left=budget.calls,
                remaining=timedelta(seconds=budget.seconds),
                diagnosis_id=key,
                events=dict.fromkeys(events),
                severe=severe,
                manual=manual,
                queued_at=now,
                queue_deadline=now + timedelta(seconds=self.settings.queue_seconds),
            )
            try:
                state = restore_checkpoint(checkpoint, key)
            except IncompatibleCheckpoint:
                job.reject_checkpoint()
            else:
                if state is not None:
                    # Before budget snapshots existed, only the checkpoint
                    # recorded the original limits. Never apply today's defaults.
                    if limits is None:
                        budget = state.limits
                        job.limits = budget
                    job.runtime_checkpoint = checkpoint
                    job.remaining = timedelta(seconds=max(0, budget.seconds - state.elapsed))
                    job.calls_left = max(0, budget.calls - state.calls_used)
                    job.queue_deadline = min(job.queue_deadline, state.deadline)
                    job.deadline = state.deadline
            entry = Entry(diagnosis_id=key)
            entry.save(db, job)
            db.add(entry)
            return job

    def update_queued(
        self, key: str, events: list[str], *, severe: bool, session: Session | None = None
    ) -> Job:
        """Apply a complete active-event snapshot without restarting the wait."""
        with self._transaction(session) as (db, now):
            entry = self._get(db, key)
            job = Job.model_validate(entry.payload)
            job.expire(now)
            if job.status == "queued":
                active = set(events)
                for event in events:
                    job.events.setdefault(event, None)
                for event, recovered in job.events.items():
                    if event not in active and recovered is None:
                        job.events[event] = now
                job.severe = severe
                if all(job.events.values()):
                    job.transition("cancelled")
            entry.save(db, job)
            return job

    def recover_event(self, key: str, event: str) -> Job:
        with self._transaction() as (db, now):
            entry = self._get(db, key)
            job = Job.model_validate(entry.payload)
            job.expire(now)
            job.events[event] = job.events[event] or now
            if job.status == "queued" and all(job.events.values()):
                job.transition("cancelled")
            entry.save(db, job)
            return job

    def _renew(self, job: Job, now: datetime) -> None:
        job.accounted_at = now
        job.lease_until = now + timedelta(seconds=self.settings.lease_seconds)
        job.heartbeat_at = now + timedelta(seconds=self.settings.heartbeat_seconds)

    def claim(self, worker: str, *, manual: bool = False) -> Job | None:
        with self._transaction() as (db, now):
            active = self._sweep(db, now)
            running = [j for _, j in active if j.status == "running"]
            ordinary = sum(not j.severe for j in running)
            for entry, job in sorted(active, key=lambda pair: not pair[1].severe):
                if job.status == "running":
                    assert job.lease_until
                    if now < job.lease_until:
                        continue
                    if job.manual != manual:
                        continue
                    job.takeovers += 1
                else:
                    cap = self.settings.concurrency
                    if len(running) >= cap or (not job.severe and ordinary >= cap - 1):
                        continue
                    # The other consumer must admit the head of the shared FIFO first.
                    if job.manual != manual:
                        return None
                    job.transition("running")
                    job.deadline = job.deadline or now + timedelta(
                        seconds=job.limits.deadline_seconds
                    )
                job.owner = Lease(
                    diagnosis_id=job.diagnosis_id, worker=worker, version=job.takeovers + 1
                )
                self._renew(job, now)
                entry.save(db, job)
                return job
            return None

    def _sweep(self, db: Session, now: datetime) -> list[tuple[Entry, Job]]:
        active = []
        rows = db.scalars(
            select(Entry)
            .where(Entry.status.in_(("queued", "running")))
            .order_by(Entry.sequence)
            .with_for_update()
        )
        for entry in rows:
            job = Job.model_validate(entry.payload)
            job.expire(now)
            if job.status == "handoff":
                entry.save(db, job)
            else:
                active.append((entry, job))
        return active

    def jobs(self, *statuses: str, keys: list[str] | None = None) -> list[Job]:
        """Reconcile expiry before returning jobs in original enqueue order."""
        with self._transaction() as (db, now):
            self._sweep(db, now)
            query = select(Entry).order_by(Entry.sequence)
            if keys is not None:
                query = query.where(Entry.diagnosis_id.in_(keys))
            if statuses:
                query = query.where(Entry.status.in_(statuses))
            return [Job.model_validate(row.payload) for row in db.scalars(query)]

    def handoffs(self) -> list[Job]:
        """Durable manual notification outbox, keyed by diagnosis ID."""
        return self.jobs("handoff")

    def get(self, key: str, *, session: Session | None = None) -> Job:
        with self._transaction(session) as (db, now):
            entry = self._get(db, key)
            job = Job.model_validate(entry.payload)
            job.expire(now)
            if job.status == "handoff":
                entry.save(db, job)
            return job

    @contextmanager
    def _write(self, lease: Lease) -> Iterator[tuple[Job, datetime]]:
        with self._transaction() as (db, now):
            entry = self._get(db, lease.diagnosis_id)
            job = Job.model_validate(entry.payload)
            job.expire(now)
            if job.status == "handoff":
                entry.save(db, job)
            elif (
                job.owner == lease
                and job.status == "running"
                and job.lease_until
                and now < job.lease_until
            ):
                job.charge(now)
                try:
                    yield job, now
                except IncompatibleCheckpoint:
                    job.reject_checkpoint()
                else:
                    entry.save(db, job)
                    return
                entry.save(db, job)
        # Raising inside the transaction would roll back the handoff and NOTIFY.
        raise LeaseLost(lease.diagnosis_id)

    def reject_checkpoint(self, lease: Lease) -> Job:
        with self._write(lease) as (job, _):
            job.reject_checkpoint()
            return job

    def release(self, lease: Lease) -> None:
        with self._write(lease) as (job, now):
            job.lease_until = now

    def heartbeat(self, lease: Lease) -> Job:
        with self._write(lease) as (job, now):
            self._renew(job, now)
            return job

    def reserve_call(self, lease: Lease) -> Job:
        with self._write(lease) as (job, _):
            if not job.calls_left:
                raise BudgetExhausted(lease.diagnosis_id)
            job.calls_left -= 1
            return job

    def checkpoint(self, lease: Lease, progress: Progress) -> Job:
        with self._write(lease) as (job, _):
            job.progress = progress
            return job

    def finish(self, lease: Lease, report: dict[str, JsonValue]) -> Job:
        with self._write(lease) as (job, _):
            if report.get("diagnosis_id", lease.diagnosis_id) != lease.diagnosis_id:
                raise ValueError("Report belongs to another diagnosis")
            job.transition("completed")
            job.report = report
            return job

    @staticmethod
    def _bound(state: State, job: Job, now: datetime) -> None:
        assert job.deadline is not None
        state.deadline = min(state.deadline, datetime.now(UTC) + (job.deadline - now))
        state.elapsed = max(state.elapsed, job.limits.seconds - job.remaining.total_seconds())
        state.limits = job.limits.model_copy(
            update={"calls": min(state.calls_used + job.calls_left, job.limits.calls)}
        )

    def load_checkpoint(self, lease: Lease) -> State | None:
        with self._write(lease) as (job, now):
            state = job.restore()
            if state is None:
                return None
            # Heartbeat accounting already excludes recovery wait. Preserve all
            # call and token reservations, but don't charge the expired lease twice.
            state.active_since = None
            self._bound(state, job, now)
            return state

    def save_checkpoint(self, lease: Lease, state: State) -> None:
        if state.task.diagnosis_id != lease.diagnosis_id:
            raise ValueError("Wrong diagnosis")
        with self._write(lease) as (job, now):
            previous = job.restore()
            if previous and previous.task != state.task:
                raise IncompatibleCheckpoint("Checkpoint task changed")
            extra = state.calls_used - (previous.calls_used if previous else 0)
            if previous and state.tokens_used < previous.tokens_used:
                raise BudgetExhausted(lease.diagnosis_id)
            if extra < 0 or extra > job.calls_left:
                raise BudgetExhausted(lease.diagnosis_id)
            job.calls_left -= extra
            if previous is None:
                self._bound(state, job, now)
            job.remaining = min(
                job.remaining, timedelta(seconds=max(0, job.limits.seconds - state.elapsed))
            )
            job.runtime_checkpoint = state.model_dump_json()
            job.progress = Progress(
                completed=tuple(r.id for r in state.history if r.status == "success"),
                evidence=tuple(state.evidence_refs),
                validation={
                    "phase": state.phase,
                    "reason": state.stop_reason,
                    "round": state.round,
                },
                pending=state.pending_checks,
            )
