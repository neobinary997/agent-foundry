"""Read bounded, fixed-template telemetry from the local orders lab only."""

import asyncio
import json
import math
import os
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Literal

import httpx
from pydantic import BaseModel, JsonValue

from .replay import Snapshot, SqlPercentile, Window, safe_event

LOG_LIMIT = 2000
SELECTOR = (
    '{job="orders",node="orders-1",__name__=~"hikaricp_connections_(active|max|pending|timeout_total)'
    '|orders_(acquire|sql|downstream)_seconds_(count|sum)|orders_sql_seconds_bucket"}'
)
type Failure = Literal["timeout", "denied", "empty"]


class Series(BaseModel):
    metric: dict[str, str]
    values: list[tuple[float, float]]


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


def apply_series(row: Snapshot, data: object) -> None:
    if not isinstance(data, list):
        raise TypeError("expected Prometheus matrix")
    counters: dict[str, float] = {}
    buckets: dict[str, dict[float, int]] = {}
    for raw in data:
        series = Series.model_validate(raw)
        name = series.metric["__name__"]
        points = [
            value
            for t, value in series.values
            if row.start.timestamp() <= t < row.end.timestamp()
            and math.isfinite(value)
            and value >= 0
        ]
        if not points:
            continue
        gauge = name.removeprefix("hikaricp_connections_")
        if gauge in ("active", "max", "pending"):
            setattr(row, gauge, max(points))
        elif len(points) >= 2:
            # A restarted counter resumes at zero. Never extrapolate to window edges.
            delta = sum(b - a if b >= a else b for a, b in pairwise(points))
            if name == "orders_sql_seconds_bucket":
                fingerprint = series.metric["fingerprint"]
                if fingerprint != "other" and delta.is_integer():
                    bound = float(series.metric["le"])
                    bins = buckets.setdefault(fingerprint, {})
                    bins[bound] = bins.get(bound, 0) + int(delta)
                continue
            counters[name] = counters.get(name, 0) + delta
    row.sql_p95 = [p for key, bins in sorted(buckets.items()) if (p := sql_percentile(key, bins))]
    row.timeouts = counters.get("hikaricp_connections_timeout_total")
    for metric in ("acquire", "sql", "downstream"):
        prefix = f"orders_{metric}_seconds_"
        count = counters.get(prefix + "count")
        total = counters.get(prefix + "sum")
        if count and total is not None:
            setattr(row, metric, {"count": count, "mean_ms": total * 1000 / count})


def apply_logs(row: Snapshot, data: object) -> None:
    if not isinstance(data, list):
        raise TypeError("expected Loki streams")
    lines = [line for stream in data for _, line in stream["values"]]
    if len(lines) >= LOG_LIMIT:
        # A capped response cannot establish whole-window counts or P99.
        raise ValueError("narrow the lab window: Loki result capped")
    latencies = []
    errors = 0
    for line in lines:
        event: dict[str, JsonValue] = json.loads(line)
        if event.get("service") != "orders" or event.get("instance") != "orders-1":
            continue
        timestamp = event.get("timestamp")
        if (
            not isinstance(timestamp, str)
            or not row.start <= datetime.fromisoformat(timestamp) < row.end
        ):
            continue
        row.events.append(safe_event(event))
        if event.get("event") == "request":
            ms = event.get("ms")
            if not isinstance(ms, (int, float)) or not math.isfinite(ms) or ms < 0:
                raise ValueError("invalid request duration")
            latencies.append(ms)
            errors += int(event["status"] != 200)
    if latencies:
        row.requests = len(latencies)
        row.error_rate = errors / row.requests
        row.p99_ms = sorted(latencies)[math.ceil(row.requests * 0.99) - 1]


async def fetch(
    client: httpx.AsyncClient, url: str, params: dict[str, str]
) -> tuple[object, Failure | None]:
    try:
        response = await client.get(url, params=params)
    except httpx.TimeoutException:
        return [], "timeout"
    if response.status_code in (401, 403):
        return [], "denied"
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise ValueError("lab query failed")
    return payload["data"]["result"], None


async def load(
    window: Window, *, prometheus_url: str | None = None, loki_url: str = "http://127.0.0.1:13100"
) -> Snapshot:
    duration = window.end - window.start
    if duration > timedelta(hours=1):
        raise ValueError("lab window exceeds one hour")
    port = os.environ.get("OPSPILOT_LAB_PROMETHEUS_PORT", "19090")
    prometheus_url = prometheus_url or f"http://127.0.0.1:{port}"
    if (
        prometheus_url not in ("http://127.0.0.1:19090", "http://127.0.0.1:29090")
        or loki_url != "http://127.0.0.1:13100"
    ):
        raise ValueError("unsupported lab Prometheus port")
    row = Snapshot.model_validate(window.model_dump())
    async with httpx.AsyncClient(trust_env=False, timeout=4) as client:
        (matrix, prom_error), (streams, log_error) = await asyncio.gather(
            fetch(
                client,
                f"{prometheus_url}/api/v1/query",
                {
                    "query": f"{SELECTOR}[{math.ceil(duration.total_seconds())}s]",
                    "time": str(window.end.timestamp()),
                },
            ),
            fetch(
                client,
                f"{loki_url}/loki/api/v1/query_range",
                {
                    "query": '{service="orders",instance="orders-1"}',
                    "start": window.start.isoformat(),
                    "end": window.end.isoformat(),
                    "limit": str(LOG_LIMIT),
                },
            ),
        )
    if prom_error:
        row.tool_errors["inspect_pool"] = prom_error
    else:
        apply_series(row, matrix)
    if log_error:
        row.tool_errors["search_logs"] = log_error
        row.tool_errors["query_metrics"] = log_error
    else:
        apply_logs(row, streams)
    return row
