"""Combine per-instance SQL histogram increments, never per-instance percentiles."""

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from math import ceil, isfinite

from pydantic import AwareDatetime, NonNegativeInt, model_validator

from opspilot.runtime.state import Value

from .causes import DEFAULTS, Distribution, Thresholds, compare_sql
from .replay import Window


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
