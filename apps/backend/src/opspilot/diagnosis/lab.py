"""Read bounded, fixed-template telemetry from the local development lab only."""

import math
from datetime import timedelta

from opspilot.catalog import DEFAULT_CATALOG, DEFAULT_SERVICE, ORDERS, Catalog, Service
from opspilot.integrations.telemetry import collect
from opspilot.integrations.telemetry import fetch as fetch

from .conversion import LOG_LIMIT as LOG_LIMIT
from .conversion import LogStream as LogStream
from .conversion import Series as Series
from .conversion import TruncatedLogs as TruncatedLogs
from .conversion import apply_logs as apply_logs
from .conversion import apply_series as apply_series
from .conversion import sql_percentile as sql_percentile
from .models import ScopedWindow, Snapshot, SourceFailure, Window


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
    bounds = {"start": window.start, "end": window.end}
    row = Snapshot.model_validate(bounds)
    (matrix, metrics_failure), (streams, logs_failure) = await collect(
        {
            "query": f"{selector(config)}[{math.ceil(duration.total_seconds())}s]",
            "time": str(window.end.timestamp()),
        },
        {
            "query": log_selector(config),
            "start": window.start.isoformat(),
            "end": window.end.isoformat(),
            "limit": str(LOG_LIMIT),
        },
        prometheus_url=prometheus_url,
        loki_url=loki_url,
    )
    prom_error: SourceFailure | None = metrics_failure
    log_error: SourceFailure | None = logs_failure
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
