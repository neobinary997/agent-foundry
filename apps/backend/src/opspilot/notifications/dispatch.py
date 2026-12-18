"""One durable card per orders diagnosis. No provider credentials in notification state."""

import json
from typing import Literal, Protocol
from urllib.parse import quote
from uuid import NAMESPACE_URL, uuid5

import httpx
from pydantic import Field, NonNegativeInt
from sqlalchemy import Engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from opspilot.diagnosis.replay import METRICS, Replay, Report, Window
from opspilot.diagnosis.report import ACTIONS
from opspilot.runtime.state import Value
from opspilot.sessions.storage import Base, Diagnosis


class Notice(Value):
    diagnosis_id: str = Field(pattern="^[a-zA-Z0-9_-]{1,128}$")
    phase: Literal["aggregating", "queued", "started", "recovered", "finished", "queue_timeout"]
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


class Card(Value):
    title: str
    text: str
    url: str | None


class Transport(Protocol):
    def send(self, key: str, message_id: str | None, card: Card) -> str: ...


class DeliveryError(Exception):
    """Unacknowledged send or update, safe to retry with the same key."""


class Feishu:
    def __init__(self, client: httpx.Client, chat_id: str):
        self.client = client
        self.chat_id = chat_id

    def send(self, key: str, message_id: str | None, card: Card) -> str:
        elements: list[object] = [
            {"tag": "div", "text": {"tag": "plain_text", "content": card.text}}
        ]
        if card.url:
            elements.append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "查看完整报告"},
                            "url": card.url,
                        }
                    ],
                }
            )
        content = json.dumps(
            {
                "config": {"update_multi": True},
                "header": {"title": {"tag": "plain_text", "content": card.title}},
                "elements": elements,
            },
            ensure_ascii=False,
        )
        path = "/open-apis/im/v1/messages"
        if message_id:
            response = self.client.patch(
                f"{path}/{quote(message_id, safe='')}", json={"content": content}
            )
        else:
            response = self.client.post(
                path,
                params={"receive_id_type": "chat_id"},
                json={
                    "receive_id": self.chat_id,
                    "msg_type": "interactive",
                    "content": content,
                    "uuid": str(uuid5(NAMESPACE_URL, key)),
                },
            )
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as error:
            raise DeliveryError("invalid response") from error
        if not isinstance(data, dict) or data.get("code") != 0:
            raise DeliveryError("unacknowledged card")
        if message_id:
            return message_id
        payload = data.get("data")
        sent = payload.get("message_id") if isinstance(payload, dict) else None
        if not isinstance(sent, str) or not sent:
            raise DeliveryError("missing message id")
        return sent


def _facts(report: Report) -> list[str]:
    lines: list[str] = [report.outcome]
    for finding in report.findings:
        # Never copy request identifiers, raw samples or free-form explanations to a group.
        for signal in ("连接获取受阻", "连接获取超时", "下游调用超时", "绝对慢查询"):
            if signal in finding.conclusion:
                lines.append(f"{finding.status} · {signal}")
                break
    for item in report.evidence:
        if item.phase == "incident" and item.metric in METRICS and item.status == "success":
            lines.append(f"{METRICS[item.metric]}：{item.value}")
    if report.gaps:
        missing = [
            name
            for name in ("P99", "SQL", "连接", "下游", "基线")
            if any(name in gap for gap in report.gaps)
        ]
        lines.append("证据缺口：" + ("、".join(missing) or "部分检查未完成"))
    if report.execution_status != "completed":
        reason = {
            "deadline_exceeded": "超过调查期限",
            "budget_exhausted": "执行预算耗尽",
            "cancelled": "调查已取消",
        }.get(report.stop_reason or "", "未完成必要采集")
        lines.append(f"调查受阻：{reason}，业务原因仍需核实。请人工接手。")
    suggestions = list(dict.fromkeys(ACTIONS[f.actions[0]] for f in report.findings))
    lines.extend("建议：" + x for x in (suggestions or [ACTIONS["check_metrics"]]))
    return lines


def _load_report(db: Session, event: Notice) -> Report:
    row = db.get(Diagnosis, event.diagnosis_id)
    if row is None or not row.report:
        raise ValueError("report not available")
    report = Report.model_validate_json(row.report)
    incident = Replay.model_validate_json(row.pair).incident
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
        f"orders · {event.severity} · {row.diagnosis_id}",
        f"影响范围：{scope}",
        f"{event.window.start.isoformat()} 至 {event.window.end.isoformat()}",
    ]
    title = "正在排查"
    url = None
    if row.phase == "queue_timeout":
        title = "排队超时"
        lines.append("调查尚未启动，请人工接手并核对等待队列。")
    elif row.phase == "finished":
        report = _load_report(db, event)
        title = {
            "completed": "诊断完成",
            "failed": "诊断失败",
            "timeout": "诊断超时",
            "cancelled": "诊断取消",
        }[report.execution_status]
        lines.extend(_facts(report))
        url = f"{base_url}/reports/{event.diagnosis_id}"
    if row.recovered:
        title = "已恢复 · " + title
    return Card(title=title, text="\n".join(lines), url=url)


class Notifications:
    def __init__(self, engine: Engine, transport: Transport, base_url: str):
        self.engine = engine
        self.transport = transport
        self.base_url = base_url.rstrip("/")

    def publish(self, event: Notice) -> bool:
        if event.phase in ("aggregating", "queued"):
            return False
        with Session(self.engine) as db, db.begin():
            row = db.get(Delivery, event.diagnosis_id, with_for_update=True)
            if row is None:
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
            elif Notice.model_validate_json(row.initial).window != event.window:
                raise ValueError("changed incident window")
            elif event.phase == "recovered" and not row.recovered:
                row.recovered = True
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
            try:
                row.message_id = self.transport.send(key, row.message_id, card)
            except (DeliveryError, httpx.HTTPError):
                return False
            row.pending = False
            return True
