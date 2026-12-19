"""One durable card per diagnosis. No provider credentials in notification state."""

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic, time
from typing import Literal
from uuid import uuid4

from pydantic import Field, NonNegativeInt
from sqlalchemy import Engine, ForeignKey, Index, func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from opspilot.config.catalog import DEFAULT_CATALOG, ORDERS, Catalog, Target
from opspilot.evidence.models import Replay, Report, Window
from opspilot.infrastructure import log_event
from opspilot.reports.presentation import TITLES, facts, period
from opspilot.runtime.state import Value
from opspilot.storage import Base, report_data

from .contracts import Card as Card
from .contracts import DeliveryError as DeliveryError
from .contracts import PermanentDeliveryError
from .contracts import Transport as Transport
from .feishu import Feishu as Feishu

type NoticePhase = Literal[
    "aggregating", "queued", "started", "recovered", "reactivated", "finished", "queue_timeout"
]


class Notice(Value):
    target: Target = ORDERS
    diagnosis_id: str = Field(pattern="^[a-zA-Z0-9_-]{1,128}$")
    phase: NoticePhase
    severity: Literal["critical", "warning"]
    window: Window
    affected_requests: NonNegativeInt | None = None


class Delivery(Base):
    __tablename__ = "notification_deliveries"
    diagnosis_id: Mapped[str] = mapped_column(primary_key=True)
    initial: Mapped[str]
    phase: Mapped[str]
    recovered: Mapped[bool]
    message_id: Mapped[str | None]
    pending: Mapped[bool]
    schedule: Mapped["DeliverySchedule"] = relationship(
        lazy="selectin", cascade="all,delete-orphan"
    )


class DeliverySchedule(Base):
    __tablename__ = "notification_schedule"
    diagnosis_id: Mapped[str] = mapped_column(
        ForeignKey("notification_deliveries.diagnosis_id"), primary_key=True
    )
    version: Mapped[int] = mapped_column(default=0, server_default="0")
    activity_sequence: Mapped[int] = mapped_column(default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt: Mapped[float] = mapped_column(default=0, server_default="0")
    claim: Mapped[str | None]
    failure: Mapped[str | None]
    __table_args__ = (Index("ix_delivery_ready", "next_attempt"),)


# Keep the first retry immediate for transient disconnects. A fifth failure
# stops automatic delivery, without discarding the desired card or message id.
BACKOFF = (0, 2, 8, 32)
LEASE_SECONDS = 60


type DeliveryStatus = Literal[
    "delivered",
    "ignored",
    "deferred",
    "retry_scheduled",
    "permanent_failure",
    "exhausted",
    "superseded",
]


@dataclass(frozen=True)
class DeliveryResult:
    status: DeliveryStatus
    phase: NoticePhase | None = None

    def __post_init__(self) -> None:
        if self.phase is None and self.status not in ("ignored", "superseded"):
            raise ValueError("Missing notification phase")

    def __bool__(self) -> bool:
        raise TypeError("Check DeliveryResult.status explicitly")


@dataclass(frozen=True)
class Attempt:
    phase: NoticePhase
    key: str
    version: int
    token: str
    target: Target
    message_id: str | None
    card: Card


def _load_report(db: Session, event: Notice) -> Report:
    raw, pair = report_data(db, event.diagnosis_id)
    report = Report.model_validate_json(raw)
    saved = Replay.model_validate_json(pair)
    if saved.target != event.target or report.target != event.target:
        raise ValueError("foreign target")
    incident = saved.incident
    if (report.diagnosis_id, incident.start, incident.end) != (
        event.diagnosis_id,
        event.window.start,
        event.window.end,
    ):
        raise ValueError("report outside incident")
    return report


def _card(db: Session, row: Delivery, base_url: str) -> Card:
    event = Notice.model_validate_json(row.initial)
    scope = "待核实" if event.affected_requests is None else f"{event.affected_requests} 个请求"
    lines = [
        f"{event.target.key} · {event.severity} · {row.diagnosis_id}",
        f"影响范围：{scope}",
        f"北京时间 · {period(event.window)}",
    ]
    title = "正在排查"
    url = None
    if row.phase == "queue_timeout":
        title = "排队超时"
        lines.append("调查尚未启动，请人工接手并核对等待队列。")
    elif row.phase == "finished":
        report = _load_report(db, event)
        title = TITLES[report.execution_status]
        lines = ["【初诊结论】" + "\n".join(facts(report)), "", lines[2], lines[0]]
        if event.affected_requests is not None:
            lines.append(f"影响范围：{scope}")
        url = f"{base_url}/reports/{event.diagnosis_id}"
    if row.recovered:
        title = "已恢复 · " + title
    return Card(title=title, text="\n".join(lines), url=url)


class Notifications:
    def __init__(
        self,
        engine: Engine,
        transport: Transport | Mapping[str, Transport],
        base_url: str,
        *,
        catalog: Catalog = DEFAULT_CATALOG,
        clock: Callable[[], float] = time,
        record: Callable[[Session, str, DeliveryResult, bool], None] | None = None,
    ):
        self.clock = clock
        self.record = record
        self.catalog = catalog
        self.engine = engine
        self.transport = transport
        self.base_url = base_url.rstrip("/")

    @contextmanager
    def _write(self, key: str) -> Iterator[tuple[Session, Delivery | None]]:
        with Session(self.engine) as db, db.begin():
            if self.engine.dialect.name == "postgresql":
                # Concurrent first deliveries cannot lock an absent row.
                db.execute(select(func.pg_advisory_xact_lock(func.hashtext("delivery:" + key))))
            elif self.engine.dialect.name == "sqlite":
                db.execute(text("BEGIN IMMEDIATE"))
            yield db, db.get(Delivery, key, with_for_update=True)

    def pending(self) -> list[str]:
        with Session(self.engine) as db:
            return list(
                db.scalars(
                    select(Delivery.diagnosis_id)
                    .join(DeliverySchedule)
                    .where(Delivery.pending, DeliverySchedule.next_attempt <= self.clock())
                    .order_by(DeliverySchedule.next_attempt, Delivery.diagnosis_id)
                    .limit(100)
                )
            )

    def enqueue(self, event: Notice, *, sequence: int | None = None) -> int | None:
        """Return the accepted card version, or None for a no-op."""
        if event.phase in ("aggregating", "queued"):
            return None
        with self._write(event.diagnosis_id) as (db, row):
            if row is None:
                if event.phase == "finished":
                    _load_report(db, event)
                row = Delivery(
                    diagnosis_id=event.diagnosis_id,
                    initial=event.model_dump_json(),
                    phase=event.phase,
                    recovered=event.phase == "recovered",
                    pending=False,
                    schedule=DeliverySchedule(version=0, activity_sequence=0),
                )
                db.add(row)
                if event.phase in ("recovered", "reactivated"):
                    row.schedule.activity_sequence = sequence or 0
                    return None
            else:
                initial = Notice.model_validate_json(row.initial)
                if initial.target != event.target or initial.window != event.window:
                    raise ValueError("changed incident window")
                if event.phase in ("recovered", "reactivated"):
                    if sequence is not None:
                        if sequence <= row.schedule.activity_sequence:
                            return None
                        row.schedule.activity_sequence = sequence
                    recovered = event.phase == "recovered"
                    if row.recovered == recovered:
                        return None
                    row.recovered = recovered
                    if row.phase in ("recovered", "reactivated"):
                        return None
                elif event.phase == "finished" and row.phase in (
                    "started",
                    "recovered",
                    "reactivated",
                ):
                    _load_report(db, event)
                    row.phase = "finished"
                elif row.phase in ("recovered", "reactivated") and event.phase in (
                    "started",
                    "queue_timeout",
                ):
                    row.phase = event.phase
                else:
                    return None
                # Keep the original card metadata, but persist the event that
                # triggered this version separately from the card lifecycle.
                row.initial = initial.model_copy(update={"phase": event.phase}).model_dump_json()
            row.schedule.version += 1
            row.schedule.attempts = 0
            row.schedule.failure = None
            row.pending = True
            if not row.schedule.claim:
                row.schedule.next_attempt = 0
            return row.schedule.version

    def publish(self, event: Notice, *, sequence: int | None = None) -> DeliveryResult:
        version = self.enqueue(event, sequence=sequence)
        if version is None:
            log_event(event.diagnosis_id, "delivery_ignored", service=event.target.service)
            return DeliveryResult("ignored", event.phase)
        return self.retry(event.diagnosis_id, version=version)

    def redeliver(self, key: str) -> DeliveryResult:
        """Requeue a dead letter after operator intervention. Never rerun diagnosis."""
        with self._write(key) as (_, row):
            if not row or row.pending or not row.schedule.failure:
                return DeliveryResult("ignored")
            row.schedule.version += 1
            row.pending = True
            row.schedule.failure = None
            row.schedule.attempts = 0
            row.schedule.next_attempt = 0
            version = row.schedule.version
        return self.retry(key, version=version)

    def _claim(self, key: str, version: int | None) -> Attempt | DeliveryResult:
        with self._write(key) as (db, row):
            now = self.clock()
            if row and version is not None and version != row.schedule.version:
                return DeliveryResult("superseded")
            if not row or not row.pending:
                return DeliveryResult("ignored")
            notice = Notice.model_validate_json(row.initial)
            target = notice.target
            phase = notice.phase
            # Legacy snapshots kept the first event even after completion.
            if phase == "started" and row.phase == "finished":
                phase = "finished"
            if row.schedule.next_attempt > now:
                log_event(key, "delivery_deferred", service=target.service)
                return DeliveryResult("deferred", phase)
            if row.schedule.attempts > len(BACKOFF):
                row.schedule.claim = None
                row.schedule.failure = "exhausted"
                row.pending = False
                log_event(key, "delivery_failed", service=target.service, error="dependency")
                result = DeliveryResult("exhausted", phase)
                if self.record:
                    self.record(db, key, result, True)
                return result
            row.schedule.attempts += 1
            row.schedule.claim = uuid4().hex
            row.schedule.next_attempt = now + LEASE_SECONDS
            return Attempt(
                phase,
                key,
                row.schedule.version,
                row.schedule.claim,
                target,
                row.message_id,
                _card(db, row, self.base_url),
            )

    def _sender(self, target: Target) -> Transport:
        try:
            receiver = self.catalog.lookup(target).receiver
        except ValueError:
            raise PermanentDeliveryError("unregistered target") from None
        if isinstance(self.transport, Mapping):
            if receiver not in self.transport:
                raise PermanentDeliveryError("missing receiver")
            return self.transport[receiver]
        if target != ORDERS:
            raise PermanentDeliveryError("unrouted target")
        return self.transport

    def _confirm(self, attempt: Attempt, message_id: str | None, permanent: bool) -> DeliveryResult:
        with self._write(attempt.key) as (db, row):
            if not row:
                return DeliveryResult("superseded", attempt.phase)
            if row.schedule.claim != attempt.token:
                # A late PATCH can overwrite an already acknowledged newer card
                # at the provider. Reassert the current card without trusting
                # the stale acknowledgement or reviving dead letters.
                if (
                    message_id
                    and attempt.message_id
                    and row.schedule.version > attempt.version
                    and not row.pending
                    and not row.schedule.failure
                ):
                    row.pending = True
                    row.schedule.attempts = 0
                    row.schedule.next_attempt = 0
                return DeliveryResult("superseded", attempt.phase)
            row.schedule.claim = None
            row.schedule.next_attempt = 0
            # The provider assigned a stable destination even if another event
            # arrived while creating this card. Keep newer content pending.
            if message_id and not row.message_id:
                row.message_id = message_id
            if row.schedule.version != attempt.version:
                return DeliveryResult("superseded", attempt.phase)
            status: DeliveryStatus
            if message_id:
                row.pending = False
                row.schedule.failure = None
                status = "delivered"
            elif permanent or row.schedule.attempts > len(BACKOFF):
                row.schedule.failure = "permanent" if permanent else "exhausted"
                row.pending = False
                status = "permanent_failure" if permanent else "exhausted"
            else:
                row.schedule.failure = "temporary"
                row.schedule.next_attempt = self.clock() + BACKOFF[row.schedule.attempts - 1]
                status = "retry_scheduled"
            result = DeliveryResult(status, attempt.phase)
            if self.record:
                self.record(db, attempt.key, result, row.schedule.attempts > 1)
            return result

    def retry(self, key: str, *, version: int | None = None) -> DeliveryResult:
        """Replay the same creation UUID or PATCH the original message.

        Provider idempotency is bounded by its deduplication window. A crash
        after POST or a delayed PATCH cannot guarantee exactly-once delivery.
        """
        attempt = self._claim(key, version)
        if isinstance(attempt, DeliveryResult):
            return attempt
        started = monotonic()
        permanent = False
        try:
            message = self._sender(attempt.target).send(key, attempt.message_id, attempt.card)
        except DeliveryError as exc:
            permanent = isinstance(exc, PermanentDeliveryError)
            message = None
        result = self._confirm(attempt, message, permanent)
        stage = "delivery" if message else "delivery_failed"
        log_event(
            key,
            "delivery_superseded" if result.status == "superseded" else stage,
            service=attempt.target.service,
            since=started,
            error=None if message else "dependency",
        )
        return result
