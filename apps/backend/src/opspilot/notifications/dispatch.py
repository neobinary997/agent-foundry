"""One durable card per diagnosis. No provider credentials in notification state."""

from collections.abc import Mapping
from time import monotonic
from typing import Literal

from pydantic import Field, NonNegativeInt
from sqlalchemy import Engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from opspilot.catalog import DEFAULT_CATALOG, ORDERS, Catalog, Target
from opspilot.diagnosis.models import Replay, Report, Window
from opspilot.operations import log_event
from opspilot.presentation import TITLES, facts, period
from opspilot.runtime.state import Value
from opspilot.storage import Base, report_data

from .contracts import Card as Card
from .contracts import DeliveryError as DeliveryError
from .contracts import Transport as Transport
from .feishu import Feishu as Feishu


class Notice(Value):
    target: Target = ORDERS
    diagnosis_id: str = Field(pattern="^[a-zA-Z0-9_-]{1,128}$")
    phase: Literal[
        "aggregating", "queued", "started", "recovered", "reactivated", "finished", "queue_timeout"
    ]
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
    ):
        self.catalog = catalog
        self.engine = engine
        self.transport = transport
        self.base_url = base_url.rstrip("/")

    def pending(self) -> list[str]:
        with Session(self.engine) as db:
            return list(db.scalars(select(Delivery.diagnosis_id).where(Delivery.pending)))

    def publish(self, event: Notice) -> bool:
        if event.phase in ("aggregating", "queued"):
            return False
        with Session(self.engine) as db, db.begin():
            row = db.get(Delivery, event.diagnosis_id, with_for_update=True)
            if row is None:
                if event.phase == "reactivated":
                    return False
                if event.phase == "finished":
                    _load_report(db, event)
                row = Delivery(
                    diagnosis_id=event.diagnosis_id,
                    initial=event.model_dump_json(),
                    phase=event.phase,
                    recovered=event.phase == "recovered",
                    pending=event.phase != "recovered",
                )
                db.add(row)
                if row.recovered:
                    return False
            elif (
                Notice.model_validate_json(row.initial).window != event.window
                or Notice.model_validate_json(row.initial).target != event.target
            ):
                raise ValueError("changed incident window")
            elif event.phase == "recovered" and not row.recovered:
                row.recovered = True
            elif event.phase == "reactivated" and row.recovered:
                row.recovered = False
            elif event.phase == "finished" and row.phase in ("started", "recovered"):
                _load_report(db, event)
                row.phase = "finished"
            elif row.phase == "recovered" and event.phase in ("started", "queue_timeout"):
                row.phase = event.phase
            else:
                return False
            row.pending = True
        return self.retry(event.diagnosis_id)

    def retry(self, key: str) -> bool:
        # Commit the desired state before I/O. A retry reads only the persisted report.
        with Session(self.engine) as db, db.begin():
            row = db.scalar(select(Delivery).where(Delivery.diagnosis_id == key).with_for_update())
            if not row or not row.pending:
                return False
            card = _card(db, row, self.base_url)
            started = monotonic()
            try:
                target = Notice.model_validate_json(row.initial).target
                receiver = self.catalog.lookup(target).receiver
                if isinstance(self.transport, Mapping):
                    if receiver not in self.transport:
                        raise DeliveryError("missing receiver")
                    sender = self.transport[receiver]
                else:
                    if target != ORDERS:
                        raise DeliveryError("unrouted target")
                    sender = self.transport
                row.message_id = sender.send(key, row.message_id, card)
            except DeliveryError:
                log_event(
                    key, "delivery", service=target.service, since=started, error="dependency"
                )
                return False
            log_event(key, "delivery", service=target.service, since=started)
            row.pending = False
            return True
