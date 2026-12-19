from asyncio import Lock
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Literal, Self
from uuid import uuid4

from pydantic import Field, JsonValue, model_validator

from opspilot.config.catalog import DEFAULT_CATALOG, ORDERS, Catalog, Metric, Name, Service, Target
from opspilot.evidence.models import Phase, Replay, Snapshot, Window, safe_event
from opspilot.evidence.observations import EvidenceStatus as EvidenceStatus
from opspilot.evidence.observations import ToolEvidence as ToolEvidence
from opspilot.integrations.tool_session import ClientSession, ToolList, connect, describe
from opspilot.runtime.state import MAX_LOG_SAMPLES

from .base import ScopedQuery


class PoolQuery(ScopedQuery):
    """Inspect pool state for one instance and window."""


class MetricsQuery(ScopedQuery):
    metric_set: Literal["basic", "requests", "error_rate", "p99_ms", "downstream", "sql", "acquire"]


class GaugeQuery(ScopedQuery):
    """Read a configured gauge peak for one window."""

    metric: Metric


class LogsQuery(ScopedQuery):
    event_type: Name
    limit: int = Field(ge=1, le=MAX_LOG_SAMPLES)
    request_id: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,128}$")

    @model_validator(mode="after")
    def scoped(self) -> Self:
        if self.request_id is not None and self.instance is None:
            raise ValueError("request lookup requires instance")
        return self


QUERIES: dict[str, type[ScopedQuery]] = {
    "query_gauge": GaugeQuery,
    "inspect_pool": PoolQuery,
    "query_metrics": MetricsQuery,
    "search_logs": LogsQuery,
}


def snapshot_queries(service: Service) -> dict[str, type[ScopedQuery]]:
    if "snapshot" not in service.toolsets:
        return {}
    return {
        name: schema
        for name, schema in QUERIES.items()
        if (name != "inspect_pool" or "pool" in service.capabilities)
        and (name != "query_gauge" or service.gauges)
    }


def snapshot_options(service: Service) -> dict[str, set[str]]:
    reserved = {"pool", "slow_sql", "downstream"}
    metrics = {"basic", "requests", "error_rate", "p99_ms"}
    for capability, metric in (
        ("slow_sql", "sql"),
        ("pool", "acquire"),
        ("downstream", "downstream"),
    ):
        if capability in service.capabilities:
            metrics.add(metric)
    return {
        "service": {service.target.service},
        "instance": {service.target.instance},
        "metric_set": metrics,
        "event_type": {
            "request",
            "exception",
            *service.capabilities,
            *(service.log_events - reserved),
        },
        "metric": set(service.gauges),
    }


def permitted(arguments: dict[str, JsonValue], options: dict[str, set[str]]) -> bool:
    for key, allowed in options.items():
        value = arguments.get(key)
        if key not in arguments or (key == "instance" and value is None):
            continue
        if not isinstance(value, str) or value not in allowed:
            return False
    return True


def restrict_schema(
    schema: dict[str, JsonValue], options: dict[str, set[str]]
) -> dict[str, JsonValue]:
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for field, values in options.items():
            prop = properties.get(field)
            if isinstance(prop, dict):
                choices: list[JsonValue] = [*sorted(values)]
                if field == "instance":
                    choices.append(None)
                prop["enum"] = choices
    return schema


def log_samples(
    snapshot: Snapshot, query: LogsQuery, target: Target = ORDERS
) -> tuple[dict[str, JsonValue], bool]:
    samples: list[JsonValue] = []
    for event in snapshot.events:
        if event.get("service") != query.service or event.get("event") != query.event_type:
            continue
        if (
            event.get("environment", target.environment if target == ORDERS else None)
            != target.environment
        ):
            continue
        if query.instance and event.get("instance") != query.instance:
            continue
        if query.request_id and event.get("request_id") != query.request_id:
            continue
        timestamp = event.get("timestamp")
        if not isinstance(timestamp, str):
            continue
        try:
            instant = datetime.fromisoformat(timestamp)
        except ValueError:
            continue
        if instant.tzinfo and snapshot.start <= instant < snapshot.end:
            samples.append(safe_event(event))
    if not samples:
        return {}, False
    # Keep short timeout bursts visible even when normal samples fill the limit.
    if query.event_type == "downstream":
        samples.sort(
            key=lambda e: isinstance(e, dict) and e.get("status") == "timeout", reverse=True
        )
    # #1 stores a selected request group, never a complete count of log events.
    return {"samples": samples[: query.limit]}, len(samples) > query.limit


class ReadOnlyTools:
    def __init__(
        self,
        diagnosis_id: str,
        pair: Replay,
        instance: str | None = None,
        loader: Callable[[Phase], Awaitable[Snapshot]] | None = None,
        catalog: Catalog = DEFAULT_CATALOG,
    ) -> None:
        self.config = catalog.lookup(pair.target)
        if instance is not None and instance != pair.target.instance:
            raise ValueError("instance outside target")
        self.diagnosis_id = diagnosis_id
        self.pair = pair
        self.loader = loader
        self.loaded: set[Phase] = set()
        self.lock = Lock()
        self.instance = pair.target.instance
        self.evidence: dict[str, ToolEvidence] = {}

    def session(self) -> AbstractAsyncContextManager[ClientSession]:
        return connect(self.list_tools, self.call)

    async def list_tools(self) -> ToolList:
        tools = describe(snapshot_queries(self.config))
        for tool in tools:
            restrict_schema(tool.inputSchema, snapshot_options(self.config))
        return tools

    async def call(self, name: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        schema = snapshot_queries(self.config).get(name)
        if schema is None:
            raise ValueError("unknown or disabled template")
        query = schema.model_validate(arguments)
        if not permitted(arguments, snapshot_options(self.config)):
            raise ValueError("unsupported capability or target")
        snapshot = self.pair.incident if query.window == "incident" else self.pair.baseline
        if self.loader:
            async with self.lock:
                if query.window not in self.loaded:
                    updated = await self.loader(query.window)
                    if (updated.start, updated.end) != (snapshot.start, snapshot.end):
                        raise ValueError("unexpected window")
                    setattr(self.pair, query.window, updated)
                    self.loaded.add(query.window)
                snapshot = getattr(self.pair, query.window)
        values: dict[str, JsonValue] = {}
        error = snapshot.tool_errors.get(name)
        if (
            self.loader
            and isinstance(query, MetricsQuery)
            and query.metric_set in ("acquire", "sql", "downstream")
        ):
            error = snapshot.tool_errors.get("inspect_pool")
        if isinstance(query, GaugeQuery) and self.loader:
            error = snapshot.tool_errors.get("inspect_pool")
        truncated = error == "truncated"
        if isinstance(query, LogsQuery) and (not error or truncated):
            values, sample_capped = log_samples(
                snapshot, query.model_copy(update={"instance": self.instance}), self.pair.target
            )
            truncated = truncated or sample_capped
            if values:
                error = None
        elif not error:
            if isinstance(query, GaugeQuery):
                if query.metric in snapshot.gauges:
                    values[query.metric] = snapshot.gauges[query.metric]
            elif isinstance(query, MetricsQuery) and query.metric_set == "basic":
                values = snapshot.model_dump(
                    include={"requests", "error_rate", "p99_ms"}, exclude_none=True
                )
            elif isinstance(query, MetricsQuery):
                value = getattr(snapshot, query.metric_set)
                if value is not None:
                    values[query.metric_set] = value
            else:
                values = snapshot.model_dump(
                    include={"active", "max", "pending", "timeouts", "wait_ms", "acquire"},
                    exclude_none=True,
                )
        for metric in ("acquire", "sql", "downstream"):
            if isinstance(stats := values.get(metric), dict):
                values[metric] = {k: v for k, v in stats.items() if k in ("count", "mean_ms")}
        if (
            isinstance(query, MetricsQuery)
            and query.metric_set == "basic"
            and "slow_sql" in self.config.capabilities
            and snapshot.sql_p95
            and (not error or self.loader)
        ):
            values["sql_p95"] = [p.model_dump(mode="json") for p in snapshot.sql_p95]
            if error:
                values["request_status"] = error
                error = None
        status: EvidenceStatus = error or ("success" if values else "empty")
        suffix = " (truncated)" if truncated and status == "success" else ""
        item = ToolEvidence(
            diagnosis_id=self.diagnosis_id,
            evidence_id=uuid4().hex,
            source=name,
            origin=(
                "loki+prometheus"
                if "sql_p95" in values
                else "prometheus"
                if name in ("inspect_pool", "query_gauge")
                or (
                    isinstance(query, MetricsQuery)
                    and query.metric_set in ("acquire", "sql", "downstream")
                )
                else "loki"
            )
            if self.loader
            else f"{self.pair.target.service}.snapshot",
            target=self.pair.target,
            phase=query.window,
            window=Window(start=snapshot.start, end=snapshot.end),
            instance=self.instance,
            status=status,
            values=values,
            truncated=truncated,
            summary=f"{query.window} {name} {status}{suffix} {values}",
        )
        self.evidence[item.evidence_id] = item
        return item.model_dump(mode="json")
