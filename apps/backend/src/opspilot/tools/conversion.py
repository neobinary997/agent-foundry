"""Normalize bounded telemetry responses without network access."""

import json
import math
from datetime import datetime
from itertools import pairwise

from pydantic import BaseModel, JsonValue

from opspilot.config.catalog import DEFAULT_SERVICE, ORDERS, Service
from opspilot.evidence.models import Snapshot, SqlPercentile, safe_event

LOG_LIMIT = 2000


class Series(BaseModel):
    metric: dict[str, str]
    values: list[tuple[float, float]]


class LogStream(BaseModel):
    values: list[tuple[str, str]]


class TruncatedLogs(ValueError):
    def __init__(self, samples: list[dict[str, JsonValue]]) -> None:
        super().__init__("narrow the lab window: Loki result capped")
        self.samples = samples


def sql_percentile(fingerprint: str, buckets: dict[float, int]) -> SqlPercentile | None:
    # Prometheus buckets are cumulative across le, even after differencing over time.
    # Do not invent a percentile when the rank is in the unbounded tail.
    count = buckets.get(math.inf, 0)
    if not count:
        return None
    ordered = sorted(buckets.items())
    if any(a[1] > b[1] for a, b in pairwise(ordered)):
        return None
    rank = math.ceil(count * 0.95)
    upper = next(le for le, n in ordered if n >= rank)
    if not math.isfinite(upper):
        return None
    return SqlPercentile(fingerprint=fingerprint, count=count, p95_ms=upper * 1000)


def apply_series(row: Snapshot, data: object, config: Service = DEFAULT_SERVICE) -> None:
    if not isinstance(data, list):
        raise TypeError("expected Prometheus matrix")
    counters: dict[str, float] = {}
    buckets: dict[str, dict[float, int]] = {}
    for raw in data:
        series = Series.model_validate(raw)
        target = config.target
        labels = {"job": target.service, "node": target.instance, "environment": target.environment}
        if any(
            series.metric.get(k, v if target == ORDERS else None) != v for k, v in labels.items()
        ):
            continue
        name = series.metric["__name__"]
        if name in config.gauges:
            samples = [
                v
                for t, v in series.values
                if row.start.timestamp() <= t < row.end.timestamp() and math.isfinite(v)
            ]
            if samples:
                peak = max(samples)
                row.gauges[name] = max(row.gauges.get(name, peak), peak)
        points = [
            value
            for t, value in series.values
            if row.start.timestamp() <= t < row.end.timestamp()
            and math.isfinite(value)
            and value >= 0
        ]
        if not points:
            continue
        gauge = name.removeprefix(config.pool_prefix + "_")
        if gauge in ("active", "max", "pending"):
            setattr(row, gauge, max(points))
        elif len(points) >= 2:
            # A restarted counter resumes at zero. Never extrapolate to window edges.
            delta = sum(b - a if b >= a else b for a, b in pairwise(points))
            if name == config.prefix + "_sql_seconds_bucket":
                fingerprint = series.metric["fingerprint"]
                if fingerprint != "other" and delta.is_integer():
                    bound = float(series.metric["le"])
                    bins = buckets.setdefault(fingerprint, {})
                    bins[bound] = bins.get(bound, 0) + int(delta)
                continue
            counters[name] = counters.get(name, 0) + delta
    row.sql_p95 = [p for key, bins in sorted(buckets.items()) if (p := sql_percentile(key, bins))]
    row.timeouts = counters.get(config.pool_prefix + "_timeout_total")
    for metric in ("acquire", "sql", "downstream"):
        prefix = f"{config.prefix}_{metric}_seconds_"
        count = counters.get(prefix + "count")
        total = counters.get(prefix + "sum")
        if count and total is not None:
            setattr(row, metric, {"count": count, "mean_ms": total * 1000 / count})


def apply_logs(row: Snapshot, data: object, config: Service = DEFAULT_SERVICE) -> None:
    if not isinstance(data, list):
        raise TypeError("expected Loki streams")
    lines = [line for stream in data for _, line in LogStream.model_validate(stream).values]
    samples = []
    latencies = []
    errors = 0
    for line in lines[:LOG_LIMIT]:
        event: dict[str, JsonValue] = json.loads(line)
        if not isinstance(event, dict):
            raise ValueError("expected structured log event")
        target = config.target
        if (
            event.get("service") != (config.log_service or target.service)
            or event.get("instance") != target.instance
            or event.get("environment", target.environment if target == ORDERS else None)
            != target.environment
        ):
            continue
        event["service"] = target.service
        timestamp = event.get("timestamp")
        if (
            not isinstance(timestamp, str)
            or not row.start <= datetime.fromisoformat(timestamp) < row.end
        ):
            continue
        samples.append(safe_event(event))
        if event.get("event") == "request":
            ms = event.get("ms")
            if not isinstance(ms, (int, float)) or not math.isfinite(ms) or ms < 0:
                raise ValueError("invalid request duration")
            latencies.append(ms)
            errors += int(event["status"] != 200)
    # A capped response can prove individual events, never whole-window statistics.
    if len(lines) >= LOG_LIMIT:
        raise TruncatedLogs(samples)
    row.events.extend(samples)
    if latencies:
        row.requests = len(latencies)
        row.error_rate = errors / row.requests
        row.p99_ms = sorted(latencies)[math.ceil(row.requests * 0.99) - 1]
