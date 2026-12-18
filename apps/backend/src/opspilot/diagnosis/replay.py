import re
from datetime import UTC, datetime
from typing import Literal, Self
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, field_validator, model_validator

from opspilot.runtime import (
    Call,
    CheckpointStore,
    Context,
    Decision,
    Event,
    Observation,
    Result,
    Runtime,
    Task,
    Tool,
    Verdict,
)

from .report import ACTIONS, Action, Finding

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


class Replay(BaseModel):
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


class Query(BaseModel):
    phase: Phase


class Evidence(BaseModel):
    evidence_id: str
    source: str = "orders.snapshot"
    phase: Phase
    window: Window
    captured: Window
    metric: str
    statistic: str
    value: int | float | None
    status: Literal["success", "missing", "error"]
    summary: str
    truncated: bool = False


class Report(BaseModel):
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

    def add_gap(self, kind: GapKind) -> None:
        if kind not in self.gap_kinds:
            self.gap_kinds.append(kind)
            self.gaps.append(GAP_DETAILS[kind][0])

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


def collect(
    snapshot: Snapshot, phase: Phase, window: Window, failed: bool = False
) -> list[Evidence]:
    items = []
    captured = Window(start=snapshot.start, end=snapshot.end)
    for metric, statistic in METRICS.items():
        value = None if failed else getattr(snapshot, metric)
        items.append(
            Evidence(
                evidence_id=f"{phase}.{metric}",
                phase=phase,
                window=window,
                captured=captured,
                metric=metric,
                statistic=statistic,
                value=value,
                status="error" if failed else "missing" if value is None else "success",
                summary=f"{statistic}：{value if value is not None else '不可用'}",
            )
        )
    return items


def render(
    task: Task, evidence: list[Evidence], reason: str | None, *, confirmed: bool = False
) -> Report:
    gaps = [f"{item.evidence_id} 不可用" for item in evidence if item.status != "success"]
    if any(item.captured != item.window for item in evidence):
        gaps.append("基线采集窗与回放窗不一致，仅展示原始统计值，请补采相邻等长基线")
    values = {item.evidence_id: item.value for item in evidence}
    for phase in ("baseline", "incident"):
        count = values[f"{phase}.requests"]
        if count is None or count < MIN_REQUESTS:
            gaps.append(f"{phase} 样本不足或未知，P99 不稳定")
    before, after = values["baseline.p99_ms"], values["incident.p99_ms"]
    slow_request = before is not None and after is not None and after > before and not confirmed
    if values["incident.error_rate"]:
        gaps.append("存在非 200 响应，需核对请求日志")
    failed = all(item.value is None for item in evidence)
    outcome: Literal["已定位阻塞点", "未发现显著异常", "证据不足", "调查失败"]
    outcome = "调查失败" if failed else "证据不足" if gaps or slow_request else "未发现显著异常"
    report = Report(
        diagnosis_id=task.diagnosis_id,
        execution_status="failed" if failed else "completed",
        stop_reason=reason,
        outcome=outcome,
        evidence=evidence,
        gaps=gaps,
        summary="",
        checked=tuple(dict.fromkeys(item.phase for item in evidence if item.status == "success")),
    )
    if slow_request:
        report.add_gap("slow_request")
    if failed:
        report.add_gap("missing")
        if not confirmed:
            report.gaps.append("请人工接手，核对数据源可用性和采集时间窗")
    return report


async def replay(
    pair: Replay, *, diagnosis_id: str | None = None, store: CheckpointStore | None = None
) -> Report:
    incident = pair.incident
    task = Task(
        diagnosis_id=diagnosis_id or uuid4().hex,
        service="orders",
        objective="双窗基础指标回放",
        start=incident.start,
        end=incident.end,
    )
    # Replay the recorded aggregates intact. Never rescale counts or interpolate P99.
    windows: dict[Phase, Window] = {
        "baseline": Window(start=task.start - (task.end - task.start), end=task.start),
        "incident": Window(start=task.start, end=task.end),
    }

    async def plan(ctx: Context, tokens: int) -> Decision:
        if ctx.results:
            return Decision(input_tokens=0, output_tokens=0)
        return Decision(
            input_tokens=0,
            output_tokens=0,
            calls=tuple(
                Call(id=phase, name="snapshot", arguments={"phase": phase}) for phase in windows
            ),
        )

    async def read(query: Query) -> Observation:
        phase = query.phase
        items = collect(getattr(pair, phase), phase, windows[phase])
        return Observation(
            summary="，".join(item.summary for item in items),
            evidence_refs=tuple(item.evidence_id for item in items if item.value is not None),
        )

    def policy(ctx: Context, results: tuple[Result, ...]) -> Verdict:
        # Exhausting the replay samples does not establish a blocking point.
        return Verdict(progress=any(r.observation and r.observation.evidence_refs for r in results))

    state = await Runtime(plan, {"snapshot": Tool(Query, read)}, policy, store=store).run(task)
    evidence = []
    for phase, window in windows.items():
        result = state.results.get(phase)
        if result and result.status == "success":
            evidence.extend(collect(getattr(pair, phase), phase, window))
        else:
            evidence.extend(collect(getattr(pair, phase), phase, window, failed=True))
    report = render(task, evidence, state.stop_reason)
    report.update_summary("\n".join([f"订单服务双窗回放：{report.outcome}", *report.gaps]))
    return report
