"""Dependency and SQL rules for scoped, read-only incident evidence."""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue, NonNegativeInt

from opspilot.evidence.models import Finding, VerifiedEvidence, Window
from opspilot.evidence.observations import ToolEvidence
from opspilot.runtime.state import Value


class Thresholds(Value):
    slow_ms: float = Field(default=500, gt=0)
    ratio: float = Field(default=2, gt=1)
    increase_ms: float = Field(default=100, gt=0)


DEFAULTS = Thresholds()


class Distribution(Value):
    fingerprint: str = Field(min_length=1)
    count: NonNegativeInt
    p95_ms: float = Field(ge=0, allow_inf_nan=False)


type SqlKind = Literal["sql_degradation", "sql_insufficient"]


def classify_sql(
    baseline: Distribution, incident: Distribution, thresholds: Thresholds = DEFAULTS
) -> SqlKind | None:
    if baseline.fingerprint != incident.fingerprint or incident.fingerprint == "other":
        return None
    if min(baseline.count, incident.count) < 30:
        return "sql_insufficient"
    if (
        incident.p95_ms >= thresholds.ratio * baseline.p95_ms
        and incident.p95_ms - baseline.p95_ms >= thresholds.increase_ms
    ):
        return "sql_degradation"
    return None


def sql_label(kind: SqlKind, baseline: Distribution, incident: Distribution) -> str:
    if kind == "sql_insufficient":
        return f"基线可信度不足（基线 {baseline.count} 次，故障窗 {incident.count} 次）"
    return "SQL 性能退化"


def compare_sql(
    baseline: Distribution, incident: Distribution, thresholds: Thresholds = DEFAULTS
) -> str | None:
    kind = classify_sql(baseline, incident, thresholds)
    return sql_label(kind, baseline, incident) if kind else None


class Occupancy(Value):
    """Direct observations for one SQL execution holding a pooled connection."""

    evidence: VerifiedEvidence
    instance: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    fingerprint: str = Field(min_length=1)
    holder_pool: str = Field(min_length=1)
    waiter_pool: str = Field(min_length=1)
    execution: Window
    holding: Window
    waiting: Window
    counterexamples_excluded: bool = False

    def explains(self, event: dict[str, JsonValue], instant: datetime, incident: Window) -> bool:
        intervals = (self.execution, self.holding, self.waiting, incident)
        return (
            self.counterexamples_excluded
            and self.holder_pool == self.waiter_pool
            and event.get("instance") == self.instance
            and event.get("request_id") == self.request_id
            and event.get("fingerprint") == self.fingerprint
            and self.execution.end == instant
            and max(w.start for w in intervals) < min(w.end for w in intervals)
        )


def _finding(
    item: ToolEvidence,
    event: dict[str, JsonValue],
    instant: datetime,
    pool: Finding | None,
    occupancy: Occupancy | None,
    thresholds: Thresholds,
) -> Finding | None:
    instance = event.get("instance")
    if (
        not isinstance(instance, str)
        or not instance
        or (item.instance and instance != item.instance)
    ):
        return None
    request = event.get("request_id")
    scope = f"实例 {instance}"
    if isinstance(request, str) and request:
        scope += f" 请求 {request}"
    ref = VerifiedEvidence(
        diagnosis_id=item.diagnosis_id, evidence_id=item.evidence_id, summary=item.summary
    )
    if event.get("event") == "downstream" and event.get("status") == "timeout":
        return Finding(
            kind="downstream_timeout",
            conclusion=f"{scope} 下游调用超时，依赖内部原因待核实",
            status="已确认",
            evidence=(ref,),
            actions=("check_downstream",),
        )
    ms = event.get("ms")
    if (
        event.get("event") != "slow_sql"
        or not isinstance(ms, (int, float))
        or ms < thresholds.slow_ms
    ):
        return None
    statement = f"{scope} 绝对慢查询（{ms} ms）"
    refs: tuple[VerifiedEvidence, ...] = (ref,)
    if pool and pool.status == "已确认":
        if (
            occupancy
            and occupancy.evidence.diagnosis_id == item.diagnosis_id
            and occupancy.explains(event, instant, item.window)
        ):
            statement += "，慢 SQL 影响了连接排队"
            refs += (occupancy.evidence, *pool.evidence)
        else:
            statement += "，与连接等待的关联未核实"
    return Finding(
        kind="slow_sql",
        conclusion=statement,
        status="已确认",
        evidence=refs,
        actions=("check_sql",),
    )


def analyze_causes(
    diagnosis_id: str,
    window: Window,
    evidence: Sequence[ToolEvidence],
    pool: Finding | None = None,
    *,
    occupancy: Occupancy | None = None,
    thresholds: Thresholds = DEFAULTS,
) -> tuple[Finding, ...]:
    """Only positive observations from log samples; never infer totals or absence."""
    if pool and any(ref.diagnosis_id != diagnosis_id for ref in pool.evidence):
        raise ValueError("foreign pool evidence")
    findings = []
    for item in evidence:
        if (
            item.diagnosis_id != diagnosis_id
            or item.phase != "incident"
            or item.window != window
            or item.status != "success"
            or item.source != "search_logs"
        ):
            continue
        samples = item.values.get("samples")
        if not isinstance(samples, list):
            continue
        for event in samples:
            if not isinstance(event, dict):
                continue
            stamp = event.get("timestamp")
            if not isinstance(stamp, str):
                continue
            try:
                instant = datetime.fromisoformat(stamp)
            except ValueError:
                continue
            if not instant.tzinfo or not window.start <= instant < window.end:
                continue
            finding = _finding(item, event, instant, pool, occupancy, thresholds)
            if finding and finding not in findings:
                findings.append(finding)
    if pool:
        findings.append(pool)
    return tuple(findings)
