"""Read bounded, fixed-template telemetry from the local development lab only."""

import asyncio
import json
import math
import os
from datetime import datetime, timedelta
from itertools import pairwise

import httpx
from pydantic import BaseModel, JsonValue

from opspilot.catalog import DEFAULT_CATALOG, DEFAULT_SERVICE, ORDERS, Catalog, Service

from .models import ScopedWindow, Snapshot, SourceFailure, SqlPercentile, Window, safe_event

LOG_LIMIT = 2000


def selector(config: Service) -> str:
    target = config.target
    env = "" if target == ORDERS else f',environment="{target.environment}"'
    return (
        "{"
        + f'job="{target.service}",node="{target.instance}"{env},__name__=~"{config.pool_prefix}_(active|max|pending|timeout_total)'
        f'|{config.prefix}_(acquire|sql|downstream)_seconds_(count|sum)|{config.prefix}_sql_seconds_bucket"'
        + "}"
    )


def log_selector(config: Service) -> str:
    target = config.target
    env = "" if target == ORDERS else f',environment="{target.environment}"'
    return (
        "{"
        + f'service="{config.log_service or target.service}",instance="{target.instance}"{env}'
        + "}"
    )


SELECTOR = selector(DEFAULT_SERVICE)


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


async def fetch(
    client: httpx.AsyncClient, url: str, params: dict[str, str]
) -> tuple[object, SourceFailure | None]:
    try:
        response = await client.get(url, params=params)
        if response.status_code in (401, 403):
            return [], "denied"
        response.raise_for_status()
        payload = response.json()
    except httpx.TimeoutException:
        return [], "timeout"
    except (httpx.HTTPError, ValueError):
        return [], "error"
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return [], "error"
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("result"), list):
        return [], "error"
    return data["result"], None


async def load(
    window: Window,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    prometheus_url: str | None = None,
    loki_url: str = "http://127.0.0.1:13100",
) -> Snapshot:
    config = catalog.lookup(window.target if isinstance(window, ScopedWindow) else ORDERS)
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
    bounds = {"start": window.start, "end": window.end}
    row = Snapshot.model_validate(bounds)
    async with httpx.AsyncClient(trust_env=False, timeout=4) as client:
        (matrix, prom_error), (streams, log_error) = await asyncio.gather(
            fetch(
                client,
                f"{prometheus_url}/api/v1/query",
                {
                    "query": f"{selector(config)}[{math.ceil(duration.total_seconds())}s]",
                    "time": str(window.end.timestamp()),
                },
            ),
            fetch(
                client,
                f"{loki_url}/loki/api/v1/query_range",
                {
                    "query": log_selector(config),
                    "start": window.start.isoformat(),
                    "end": window.end.isoformat(),
                    "limit": str(LOG_LIMIT),
                },
            ),
        )
    if not prom_error:
        try:
            apply_series(row, matrix, config)
        except (ValueError, KeyError, TypeError, OverflowError):
            # A malformed series may follow a valid gauge. Discard the partial matrix.
            row = Snapshot.model_validate(bounds)
            prom_error = "error"
    if prom_error:
        row.tool_errors["inspect_pool"] = prom_error
    if not log_error:
        try:
            apply_logs(row, streams, config)
        except TruncatedLogs as exc:
            row.events.extend(exc.samples)
            log_error = "truncated"
        except (ValueError, KeyError, TypeError, OverflowError):
            log_error = "error"
    if log_error:
        row.tool_errors["search_logs"] = log_error
        row.tool_errors["query_metrics"] = log_error
    return row
