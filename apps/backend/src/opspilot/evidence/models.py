import re
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    FiniteFloat,
    JsonValue,
    field_validator,
    model_validator,
)

from opspilot.config.catalog import ORDERS, Metric, Target
from opspilot.runtime import Event
from opspilot.runtime.state import Value

type Action = Literal[
    "check_sql",
    "check_pool",
    "check_downstream",
    "check_metrics",
    "check_logs",
    "narrow_window",
    "check_source",
]
ACTIONS: dict[Action, str] = {
    "check_sql": "对照同窗慢查询与连接占用时间，核实两者是否相关。",
    "check_pool": "核对连接等待数和获取耗时，区分池满与请求受阻。",
    "check_downstream": "核对依赖调用耗时与超时记录，定位受影响的调用。",
    "check_metrics": "补采相邻等长窗口的请求量、错误率和 P99，核实变化。",
    "check_logs": "按实例和请求编号复核同窗慢请求日志，对照连接获取、SQL 和下游耗时。",
    "narrow_window": "缩短查询窗口，分段核对日志，避免从截断样例推算总量。",
    "check_source": "核对监控和日志数据源的可用性与读取权限，再复查原时间窗。",
}


class VerifiedEvidence(Value):
    diagnosis_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)


type FindingKind = Literal[
    "pool_blocked",
    "pool_timeout",
    "downstream_timeout",
    "slow_sql",
    "sql_degradation",
    "sql_insufficient",
    "unknown",
]


class Finding(Value):
    kind: FindingKind = "unknown"
    conclusion: str = Field(min_length=1)
    status: Literal["已确认", "待核实", "观察"]
    evidence: tuple[VerifiedEvidence, ...] = Field(min_length=1)
    actions: tuple[Action, ...] = Field(min_length=1)


class LockedReport(Value):
    diagnosis_id: str = Field(min_length=1)
    outcome: str = Field(min_length=1)
    findings: tuple[Finding, ...] = ()
    gaps: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_references(self) -> Self:
        seen: dict[str, VerifiedEvidence] = {}
        for finding in self.findings:
            for item in finding.evidence:
                if item.diagnosis_id != self.diagnosis_id:
                    raise ValueError("cross-diagnosis evidence")
                if seen.setdefault(item.evidence_id, item) != item:
                    raise ValueError("conflicting evidence for one id")
        return self


# Below 100 samples the nearest-rank P99 is the maximum.
MIN_REQUESTS = 100
METRICS = {
    "requests": "窗口内请求总数",
    "error_rate": "非 200 响应数 / 请求总数",
    "p99_ms": "请求耗时 P99（最近秩，毫秒）",
}
type Phase = Literal["baseline", "incident"]
type SourceFailure = Literal["empty", "timeout", "denied", "error", "truncated"]
CHECK_LABELS = {
    "baseline": "基线指标",
    "incident": "故障窗指标",
    "pool": "连接池",
    "pool_logs": "连接获取日志",
    "slow_sql": "慢查询日志",
    "downstream": "下游调用日志",
}
type GapKind = Literal["slow_request", "truncated", "timeout", "denied", "error", "missing"]
GAP_DETAILS: dict[GapKind, tuple[str, Action]] = {
    "slow_request": ("P99 上升，缺少慢请求在各环节的耗时明细", "check_logs"),
    "truncated": ("日志已截断，无法统计完整窗口的请求指标", "narrow_window"),
    "timeout": ("部分现场证据采集超时", "check_source"),
    "denied": ("数据源拒绝访问，部分现场证据不可用", "check_source"),
    "error": ("数据源查询或解析失败，部分现场证据不可用", "check_source"),
    "missing": ("双窗请求指标均不可用", "check_metrics"),
}


class Window(BaseModel):
    start: AwareDatetime
    end: AwareDatetime

    @field_validator("start", "end")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("timestamp outside UTC range") from exc

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("empty snapshot window")
        return self


def safe_event(event: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # Retain only diagnostic scalars, including when a loader appends raw log events.
    labels = {
        "service",
        "event",
        "timestamp",
        "request_id",
        "instance",
        "target",
        "environment",
        "fingerprint",
        "status",
    }
    return {
        key: value
        for key, value in event.items()
        if (
            key in labels
            and isinstance(value, str)
            and re.fullmatch(r"[a-zA-Z0-9_.:+-]{1,128}", value)
        )
        or (
            key in {"status", "ms", "waiting"}
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        )
        or (key == "timeout" and isinstance(value, bool))
    }


class SqlPercentile(BaseModel):
    fingerprint: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    count: int = Field(ge=0, strict=True)
    p95_ms: float = Field(ge=0, allow_inf_nan=False)


class Snapshot(Window):
    gauges: dict[Metric, FiniteFloat] = Field(default_factory=dict, max_length=32)
    sql_p95: list[SqlPercentile] = Field(default_factory=list, max_length=1000)
    tool_errors: dict[str, SourceFailure] = Field(default_factory=dict)
    max: float | None = None
    active: float | None = None
    pending: float | None = None
    timeouts: float | None = None
    wait_ms: float | None = None
    acquire: dict[str, float | None] | None = None
    sql: dict[str, float | None] | None = None
    downstream: dict[str, float | None] | None = None
    events: list[dict[str, JsonValue]] = Field(default_factory=list)
    requests: int | None = Field(None, ge=0, strict=True)
    error_rate: float | None = Field(None, ge=0, le=1, strict=True)
    p99_ms: float | None = Field(None, ge=0, allow_inf_nan=False, strict=True)

    @field_validator("events")
    @classmethod
    def redact(cls, events: list[dict[str, JsonValue]]) -> list[dict[str, JsonValue]]:
        return [safe_event(event) for event in events]

    @field_validator("acquire", "sql", "downstream")
    @classmethod
    def aggregates(cls, stats: dict[str, float | None] | None) -> dict[str, float | None] | None:
        if stats is None:
            return None
        return {k: v for k, v in stats.items() if k in ("count", "mean_ms")}


class ScopedWindow(Window):
    target: Target


Question = Annotated[
    str, Field(min_length=2, max_length=300, pattern=r"^[\p{Han}a-zA-Z0-9 ，。、（）()_.%?？-]+$")
]


class DiagnosisTarget(BaseModel):
    question: Question | None = None
    format_version: Literal[1] = 1
    target: Target = ORDERS
    baseline: Snapshot
    incident: Snapshot

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.baseline.end > self.incident.start:
            raise ValueError("overlapping or reversed snapshots")
        if self.incident.end - self.incident.start > self.incident.start - datetime.min.replace(
            tzinfo=UTC
        ):
            raise ValueError("replay baseline outside UTC range")
        return self


Replay = DiagnosisTarget


class Evidence(BaseModel):
    format_version: Literal[1] = 1
    target: Target = ORDERS
    evidence_id: str
    source: str = f"{ORDERS.service}.snapshot"
    phase: Phase
    window: Window
    captured: Window
    metric: str
    statistic: str
    value: int | float | None
    status: Literal["success", "missing", "error"]
    summary: str
    truncated: bool = False


type GapCode = (
    GapKind
    | Literal[
        "metric",
        "baseline_window",
        "samples",
        "errors",
        "handoff",
        "occupancy",
        "pool",
        "slow_sql",
        "downstream",
        "impact",
        "interrupted",
        "legacy",
    ]
)


class Hypothesis(BaseModel):
    explanation: str = Field(
        min_length=2, max_length=160, pattern=r"^[\p{Han}a-zA-Z0-9 ，。、（）()_.%-]+$"
    )
    evidence_ids: list[str] = Field(min_length=1, max_length=5)


class Report(BaseModel):
    hypothesis: Hypothesis | None = None
    used_template: bool = Field(default=False, exclude=True)
    format_version: Literal[1] = 1
    target: Target = ORDERS
    findings: tuple[Finding, ...] = ()
    trace: list[Event] = Field(default_factory=list)
    observations: list[dict[str, JsonValue]] = Field(default_factory=list)
    diagnosis_id: str
    execution_status: Literal["partial", "failed", "completed", "timeout", "cancelled"]
    stop_reason: str | None
    outcome: Literal["已定位阻塞点", "未发现显著异常", "证据不足", "调查失败"]
    evidence: list[Evidence]
    gaps: list[str]
    summary: str
    checked: tuple[str, ...] = ()
    gap_kinds: list[GapKind] = Field(default_factory=list)

    # Older JSON contains only display strings and the subset of gaps with follow-up actions.
    gap_codes: list[GapCode] = Field(default_factory=list)

    def _aligned_codes(self) -> list[GapCode]:
        # A missing position cannot be inferred from historical display text.
        if len(self.gap_codes) != len(self.gaps):
            return ["legacy"] * len(self.gaps)
        return self.gap_codes

    def gap_entries(self) -> list[tuple[GapCode, str]]:
        return list(zip(self._aligned_codes(), self.gaps, strict=True))

    def record_gap(self, code: GapCode, message: str) -> None:
        self.gap_codes = self._aligned_codes()
        self.gap_codes.append(code)
        self.gaps.append(message)

    def add_gap(self, kind: GapKind) -> None:
        if kind not in self.gap_kinds:
            self.gap_kinds.append(kind)
            self.record_gap(kind, GAP_DETAILS[kind][0])

    @property
    def check_summary(self) -> str:
        labels = [CHECK_LABELS[key] for key in self.checked if key in CHECK_LABELS]
        return "已查：" + "、".join(labels) if labels else ""

    @property
    def follow_up(self) -> list[str]:
        actions = list(dict.fromkeys(ACTIONS[GAP_DETAILS[kind][1]] for kind in self.gap_kinds))
        if self.gaps and not self.findings and not actions:
            return [ACTIONS["check_metrics"]]
        return actions

    def update_summary(self, conclusion: str) -> None:
        lines = [conclusion]
        if self.check_summary:
            lines.append(self.check_summary)
        lines.extend(f"建议：{action}" for action in self.follow_up)
        values = {item.evidence_id: item.value for item in self.evidence}
        for metric in METRICS:
            before, after = values[f"baseline.{metric}"], values[f"incident.{metric}"]
            if before is not None and after is not None:
                lines.append(f"[baseline.{metric}] {before} → [incident.{metric}] {after}")
        self.summary = "\n".join(lines)

    @model_validator(mode="after")
    def classify_interruption(self) -> Self:
        self.mark_partial()
        return self

    def mark_partial(self) -> None:
        # Previously stored reports labelled every budget stop as failed.
        if (
            self.execution_status == "failed"
            and self.stop_reason == "budget_exhausted"
            and self.outcome == "已定位阻塞点"
            and any(f.status == "已确认" for f in self.findings)
        ):
            self.execution_status = "partial"
