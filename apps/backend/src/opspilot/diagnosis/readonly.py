from asyncio import Lock
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Literal, Self
from uuid import uuid4

from mcp import ClientSession, types
from mcp.server import Server
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from opspilot.catalog import DEFAULT_CATALOG, ORDERS, Catalog, Target
from opspilot.runtime.state import MAX_LOG_SAMPLES

from .models import Phase, Replay, Snapshot, SourceFailure, Window, safe_event

type EvidenceStatus = Literal["success"] | SourceFailure


class PoolQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service: str
    window: Phase
    instance: str | None = None


class MetricsQuery(PoolQuery):
    metric_set: Literal["basic", "requests", "error_rate", "p99_ms", "downstream", "sql", "acquire"]


class LogsQuery(PoolQuery):
    event_type: Literal["pool", "request", "slow_sql", "downstream", "exception"]
    limit: int = Field(ge=1, le=MAX_LOG_SAMPLES)
    request_id: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,128}$")

    @model_validator(mode="after")
    def scoped(self) -> Self:
        if self.request_id is not None and self.instance is None:
            raise ValueError("request lookup requires instance")
        return self


QUERIES: dict[str, type[PoolQuery]] = {
    "inspect_pool": PoolQuery,
    "query_metrics": MetricsQuery,
    "search_logs": LogsQuery,
}


class ToolEvidence(BaseModel):
    diagnosis_id: str
    evidence_id: str
    source: str
    target: Target = ORDERS
    origin: str = f"{ORDERS.service}.snapshot"
    phase: Phase
    window: Window
    instance: str | None
    status: EvidenceStatus
    summary: str
    values: dict[str, JsonValue]
    truncated: bool = False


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
        server: Server[None] = Server("diagnostic-snapshot")
        register: Callable[[], Callable[[Callable[[], Awaitable[list[types.Tool]]]], object]] = (
            server.list_tools
        )
        register()(self.list_tools)
        server.call_tool()(self.call)
        return create_connected_server_and_client_session(server)

    async def list_tools(self) -> list[types.Tool]:
        return [
            types.Tool(
                name=name,
                inputSchema=model.model_json_schema(),
                annotations=types.ToolAnnotations(readOnlyHint=True),
            )
            for name, model in QUERIES.items()
        ]

    async def call(self, name: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if name not in QUERIES:
            raise ValueError("unknown template")
        query = QUERIES[name].model_validate(arguments)
        if query.service != self.pair.target.service:
            raise ValueError("service outside diagnosis")
        if isinstance(query, LogsQuery):
            capability: str = query.event_type
        elif isinstance(query, MetricsQuery):
            capability = {"sql": "slow_sql", "acquire": "pool"}.get(
                query.metric_set, query.metric_set
            )
        else:
            capability = "pool"
        if (
            capability in ("pool", "slow_sql", "downstream")
            and capability not in self.config.capabilities
        ):
            raise ValueError("unsupported capability")
        if query.instance is not None and query.instance != self.instance:
            raise ValueError("instance outside diagnosis")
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
        truncated = error == "truncated"
        if isinstance(query, LogsQuery) and (not error or truncated):
            values, sample_capped = log_samples(
                snapshot, query.model_copy(update={"instance": self.instance}), self.pair.target
            )
            truncated = truncated or sample_capped
            if values:
                error = None
        elif not error:
            if isinstance(query, MetricsQuery) and query.metric_set == "basic":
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
                if name == "inspect_pool"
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
