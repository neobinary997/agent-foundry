"""Single-consumer alert lifecycle. The scheduler owns actual start and completion."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from opspilot.config.catalog import DEFAULT_CATALOG, ORDERS, Catalog, Target
from opspilot.runtime.state import Value

type Severity = Literal["warning", "critical"]
type Key = tuple[str, str, datetime]
type Action = Literal["enqueue", "update", "cancel", "supplement", "recover", "reuse"]


class Alert(Value):
    source: str = Field(min_length=1)
    fingerprint: str = Field(min_length=1)
    start: AwareDatetime
    service: str
    kind: str
    severity: Severity
    target: Target | None = None
    resolved: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_time(self) -> "Alert":
        if self.resolved is not None and self.resolved < self.start:
            raise ValueError("resolution precedes alert")
        return self

    @property
    def key(self) -> Key:
        scope = self.target.key if self.target else self.service
        source = self.source if scope == ORDERS.key else f"{self.source}:{scope}"
        return source, self.fingerprint, self.start.astimezone(UTC)


@dataclass(frozen=True)
class Rule:
    family: str
    critical_signal: bool = False


@dataclass(frozen=True)
class Decision:
    action: Action
    diagnosis_id: str
    events: tuple[Key, ...]
    severity: Severity
    parent_id: str | None
    window: tuple[datetime, datetime] | None


@dataclass
class Investigation:
    service: str
    family: str
    anchor: datetime
    deadline: datetime
    parent_id: str | None
    target: Target | None = None
    id: str = field(default_factory=lambda: uuid4().hex)
    phase: Literal["aggregating", "queued", "running", "completed", "cancelled"] = "aggregating"
    events: dict[Key, Alert] = field(default_factory=dict)
    finished: datetime | None = None
    window: tuple[datetime, datetime] | None = None
    severity: Severity = "warning"

    def decision(self, action: Action, *keys: Key) -> Decision:
        return Decision(action, self.id, keys, self.severity, self.parent_id, self.window)


class Lifecycle:
    """Rules map (service, alert type, severity) to a predefined correlation family."""

    def __init__(
        self,
        rules: Mapping[tuple[str, str, Severity], Rule],
        *,
        wait: timedelta = timedelta(seconds=30),
        cooldown: timedelta = timedelta(minutes=5),
        proximity: timedelta = timedelta(minutes=5),
    ):
        if min(wait, cooldown, proximity) < timedelta():
            raise ValueError("negative alert interval")
        self.rules = dict(rules)
        self.wait = wait
        self.cooldown = cooldown
        self.proximity = proximity
        self.investigations: dict[str, Investigation] = {}
        self.owners: dict[Key, str] = {}
        self.received: dict[Key, Alert] = {}
        self.resolutions: dict[Key, datetime] = {}

    def _active(self, job: Investigation) -> tuple[Key, ...]:
        return tuple(key for key in job.events if key not in self.resolutions)

    def active_diagnoses(self) -> set[str]:
        # Reused events belong to a report without changing its original investigation window.
        return {owner for key, owner in self.owners.items() if key not in self.resolutions}

    def _match(self, alert: Alert, rule: Rule, now: datetime) -> Investigation | None:
        for job in reversed(self.investigations.values()):
            if (job.target or ORDERS) != (alert.target or ORDERS):
                continue
            if (job.service, job.family) != (alert.service, rule.family):
                continue
            if job.phase == "cancelled" or abs(alert.start - job.anchor) > self.proximity:
                continue
            if job.finished and now >= job.finished + self.cooldown:
                continue
            return job
        return None

    def _resolve(self, alert: Alert) -> list[Decision]:
        assert alert.resolved is not None
        key = alert.key
        if key in self.resolutions:
            return []
        self.resolutions[key] = alert.resolved
        if key not in self.owners:
            return []
        job = self.investigations[self.owners[key]]
        if job.phase in ("aggregating", "queued"):
            active = self._active(job)
            if not active:
                job.phase = "cancelled"
                return [job.decision("cancel", *job.events)]
            job.severity = (
                "critical"
                if any(job.events[k].severity == "critical" for k in active)
                else "warning"
            )
            return [job.decision("update", *active)] if job.phase == "queued" else []
        return [job.decision("recover", key)]

    def _fire(self, alert: Alert, now: datetime) -> list[Decision]:
        key = alert.key
        rule = self.rules.get(
            (alert.target.key if alert.target else alert.service, alert.kind, alert.severity)
        )
        if not rule or key in self.resolutions:
            return []
        previous = self.received.get(key)
        if previous and (
            previous.severity == "critical"
            or alert.severity != "critical"
            or (previous.service, previous.kind) != (alert.service, alert.kind)
        ):
            return []
        self.received[key] = alert
        job = self.investigations[self.owners[key]] if previous else self._match(alert, rule, now)
        if job and job.phase == "cancelled":
            job = None
        parent = None
        if job and job.finished:
            upgraded = alert.severity == "critical" and job.severity != "critical"
            new_signal = rule.critical_signal and not any(
                a.kind == alert.kind for a in job.events.values()
            )
            if not upgraded and not new_signal:
                self.owners[key] = job.id
                return [job.decision("reuse", key)]
            parent = job.id
            job = None
        if not job:
            job = Investigation(
                alert.service,
                rule.family,
                alert.start,
                now + self.wait,
                parent,
                target=alert.target,
            )
            self.investigations[job.id] = job
        job.events[key] = alert
        self.owners[key] = job.id
        if alert.severity == "critical":
            job.severity = "critical"
            job.deadline = min(job.deadline, now)
        if job.phase == "running":
            return [job.decision("supplement", key)]
        if job.phase == "queued":
            return [job.decision("update", *self._active(job))]
        return []

    def receive(self, alerts: Iterable[Alert], now: datetime) -> list[Decision]:
        if now.utcoffset() is None:
            raise ValueError("receipt time must be timezone aware")
        decisions = []
        for alert in alerts:
            decisions.extend(self._resolve(alert) if alert.resolved else self._fire(alert, now))
        return decisions + self.tick(now)

    def tick(self, now: datetime) -> list[Decision]:
        result = []
        for job in self.investigations.values():
            if job.phase == "aggregating" and now >= job.deadline:
                job.phase = "queued"
                result.append(job.decision("enqueue", *self._active(job)))
        return result

    def started(self, key: str, start: datetime, end: datetime) -> None:
        job = self.investigations[key]
        if (
            job.phase != "queued"
            or start.utcoffset() is None
            or end.utcoffset() is None
            or start >= end
        ):
            raise ValueError("invalid start or investigation window")
        job.phase = "running"
        job.window = (start, end)

    def completed(self, key: str, now: datetime) -> None:
        job = self.investigations[key]
        if job.phase != "running" or now.utcoffset() is None:
            raise ValueError("expected running diagnosis and aware time")
        job.phase = "completed"
        job.finished = now


def rules_for(catalog: Catalog) -> dict[tuple[str, str, Severity], Rule]:
    return {
        (entry.target.key, kind, level): Rule(entry.alert_family, kind in entry.critical_signals)
        for entry in catalog.entries
        for kind in ("latency", "pool", "sql", "downstream")
        for level in ("warning", "critical")
    }


RULES = rules_for(DEFAULT_CATALOG)
