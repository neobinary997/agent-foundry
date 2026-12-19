"""Combine per-instance SQL histogram increments, never per-instance percentiles."""

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from math import ceil, isfinite

from pydantic import AwareDatetime, NonNegativeInt, model_validator

from opspilot.evidence.models import Finding, VerifiedEvidence, Window
from opspilot.evidence.observations import ToolEvidence
from opspilot.rules.causes import (
    DEFAULTS,
    Distribution,
    Thresholds,
    classify_sql,
    compare_sql,
    sql_label,
)
from opspilot.runtime.state import Value


class Histogram(Value):
    """Non-cumulative bucket increments keyed by upper bound in milliseconds."""

    service: str
    fingerprint: str
    interval: Window
    bins: dict[float, NonNegativeInt]

    @model_validator(mode="after")
    def bounds(self) -> "Histogram":
        if any(ms < 0 or not isfinite(ms) for ms in self.bins):
            raise ValueError("invalid SQL time bucket")
        return self


class Execution(Value):
    service: str
    fingerprint: str
    timestamp: AwareDatetime
    ms: float


class Assessment(Value):
    baseline: Distribution
    incident: Distribution
    slow: tuple[Execution, ...]
    relative: str | None


def summarize(fingerprint: str, counts: Counter[float]) -> Distribution:
    rank = ceil(counts.total() * 0.95)
    p95 = 0.0
    for ms, n in sorted(counts.items()):
        rank -= n
        if rank <= 0:
            p95 = ms
            break
    return Distribution(fingerprint=fingerprint, count=counts.total(), p95_ms=p95)


def assess_sql(
    service: str,
    fingerprint: str,
    window: Window,
    histograms: Iterable[Histogram],
    events: Iterable[Execution] = (),
    thresholds: Thresholds = DEFAULTS,
) -> Assessment:
    start: datetime = window.start - (window.end - window.start)
    before: Counter[float] = Counter()
    after: Counter[float] = Counter()
    for h in histograms:
        if h.service != service or h.fingerprint != fingerprint:
            continue
        if start <= h.interval.start and h.interval.end <= window.start:
            before.update(h.bins)
        elif window.start <= h.interval.start and h.interval.end <= window.end:
            after.update(h.bins)
    baseline = summarize(fingerprint, before)
    incident = summarize(fingerprint, after)
    slow = tuple(
        e
        for e in events
        if fingerprint != "other"
        and e.service == service
        and e.fingerprint == fingerprint
        and window.start <= e.timestamp < window.end
        and e.ms >= thresholds.slow_ms
    )
    return Assessment(
        baseline=baseline,
        incident=incident,
        slow=slow,
        relative=compare_sql(baseline, incident, thresholds),
    )


def sql_findings(
    diagnosis_id: str,
    window: Window,
    items: dict[str, ToolEvidence],
    thresholds: Thresholds = DEFAULTS,
) -> tuple[Finding, ...]:
    def samples(item: ToolEvidence | None, expected: Window) -> dict[str, Distribution]:
        if (
            not item
            or item.status != "success"
            or item.diagnosis_id != diagnosis_id
            or item.source != "query_metrics"
            or item.window != expected
            or item.phase != ("incident" if expected == window else "baseline")
        ):
            return {}
        values = item.values.get("sql_p95")
        if not isinstance(values, list):
            return {}
        distributions = [Distribution.model_validate(v) for v in values]
        return {d.fingerprint: d for d in distributions if d.fingerprint != "other"}

    baseline = items.get("baseline")
    incident = items.get("incident")
    if not incident:
        return ()
    start = window.start - (window.end - window.start)
    prior = samples(baseline, Window(start=start, end=window.start))
    findings = []
    for key, after in samples(incident, window).items():
        before = prior.get(key, Distribution(fingerprint=key, count=0, p95_ms=0))
        kind = classify_sql(before, after, thresholds)
        if kind is None:
            continue
        result = sql_label(kind, before, after)
        refs = []
        for source, sample in ((baseline, before), (incident, after)):
            if source and sample.count:
                refs.append(
                    VerifiedEvidence(
                        diagnosis_id=diagnosis_id,
                        evidence_id=source.evidence_id,
                        summary=source.summary,
                    )
                )
        findings.append(
            Finding(
                kind=kind,
                conclusion=f"SQL {key} {result}（P95 桶上界 {before.p95_ms:g} → {after.p95_ms:g} ms）"
                if before.count
                else f"SQL {key} {result}",
                status="已确认" if kind == "sql_degradation" else "待核实",
                evidence=tuple(refs),
                actions=("check_sql",),
            )
        )
    return tuple(findings)
