"""Bind read-only tools to a single investigation and its trusted catalog."""

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from pydantic import JsonValue

from opspilot.config.catalog import Catalog, Service
from opspilot.evidence.hypotheses import Hypothesis, propose_hypothesis
from opspilot.evidence.models import (
    Phase,
    Replay,
    Snapshot,
)
from opspilot.evidence.observations import ToolEvidence
from opspilot.integrations.tool_session import ClientSession, request
from opspilot.knowledge import retrieval
from opspilot.runtime import (
    Call,
    Observation,
    Tool,
    ToolError,
)
from opspilot.runtime.executor import Query, RegisteredTool

from .base import Scope, ScopedQuery, Toolset
from .readonly import (
    QUERIES,
    ReadOnlyTools,
    permitted,
    restrict_schema,
    snapshot_options,
    snapshot_queries,
)


async def invoke(client: ClientSession, name: str, args: ScopedQuery) -> ToolEvidence:
    params = args.model_dump(mode="json", exclude_none=True)
    return await request(client, name, params, ToolEvidence)


def observation(name: str, args: ScopedQuery, item: ToolEvidence) -> Observation:
    params = args.model_dump(mode="json", exclude_none=True)
    key: str | None = None
    if name == "query_metrics" and params.get("metric_set") == "basic":
        key = args.window
    elif args.window == "incident":
        if name == "inspect_pool":
            key = "pool"
        elif (
            name == "search_logs"
            and params.get("event_type") in ("pool", "slow_sql", "downstream")
            and not params.get("request_id")
        ):
            key = "pool_logs" if params["event_type"] == "pool" else str(params["event_type"])
    purpose = {
        "pool": "检查连接等待与超时",
        "pool_logs": "复核请求获取超时",
        "slow_sql": "核对同窗慢查询反例",
        "downstream": "核对下游超时",
        "baseline": "建立基线",
        "incident": "检查请求延迟与错误率",
    }
    return Observation(
        summary=item.summary[:600],
        evidence_refs=(item.evidence_id,),
        data={
            "check": key,
            "request_sample": name == "search_logs"
            and params.get("event_type") == "request"
            and not params.get("request_id"),
            "item": item.model_dump(mode="json"),
            "purpose": purpose.get(key or "", "补查现场信号"),
        },
    )


@dataclass(frozen=True)
class BoundTool(Tool[ScopedQuery]):
    options: dict[str, set[str]]

    def schema(self) -> dict[str, JsonValue]:
        return restrict_schema(super().schema(), self.options)

    def prepare(self, call: Call) -> Query | None:
        if not permitted(call.arguments, self.options):
            return None
        return super().prepare(call)


def bind(
    diagnosis_id: str,
    pair: Replay,
    config: Service,
    provider: Toolset,
    name: str,
    schema: type[ScopedQuery],
) -> RegisteredTool:
    async def execute(args: ScopedQuery) -> Observation:
        target = pair.target
        if args.service != target.service or args.instance not in (None, target.instance):
            raise ToolError("query outside target")
        window = pair.incident if args.window == "incident" else pair.baseline
        scope = Scope(diagnosis_id, target, window.start, window.end)
        item = await provider.read(scope, name, args)
        if (
            item.diagnosis_id != diagnosis_id
            or item.target != target
            or item.instance != target.instance
            or item.source != name
            or item.phase != args.window
            or not item.evidence_id.strip()
            or (item.window.start, item.window.end) != (scope.start, scope.end)
        ):
            raise ToolError("unexpected evidence scope")
        return observation(name, args, item)

    options = (
        snapshot_options(config)
        if provider.name == "snapshot"
        else {"service": {config.target.service}, "instance": {config.target.instance}}
    )
    return BoundTool(schema, execute, options)


def validate(toolsets: tuple[Toolset, ...]) -> None:
    # Reserve disabled names too, so a provider cannot impersonate a built-in check.
    groups = {"snapshot", "runbooks"}
    names = {*QUERIES, "read_runbook", "propose_hypothesis"}
    for provider in toolsets:
        if provider.name in groups or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", provider.name):
            raise ValueError("duplicate or invalid toolset name")
        groups.add(provider.name)
        for name, schema in provider.queries.items():
            if not issubclass(schema, ScopedQuery):
                raise ValueError("tool requires a scoped query")
            if name in names or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
                raise ValueError("duplicate or invalid tool name")
            names.add(name)


@asynccontextmanager
async def registry(
    diagnosis_id: str,
    pair: Replay,
    catalog: Catalog,
    loader: Callable[[Phase], Awaitable[Snapshot]] | None = None,
    toolsets: tuple[Toolset, ...] = (),
) -> AsyncIterator[dict[str, RegisteredTool]]:
    config = catalog.lookup(pair.target)
    validate(toolsets)
    registered: dict[str, RegisteredTool] = {
        "propose_hypothesis": Tool(Hypothesis, propose_hypothesis)
    }
    if "runbooks" in config.toolsets and config.runbooks:
        registered["read_runbook"] = retrieval(config.runbooks)
    async with AsyncExitStack() as stack:
        providers = toolsets
        if queries := snapshot_queries(config):
            tools = ReadOnlyTools(
                diagnosis_id, pair.model_copy(deep=True), loader=loader, catalog=catalog
            )
            client = await stack.enter_async_context(tools.session())

            async def read_snapshot(scope: Scope, name: str, args: ScopedQuery) -> ToolEvidence:
                return await invoke(client, name, args)

            providers = (Toolset("snapshot", queries, read_snapshot), *providers)
        for provider in providers:
            if provider.name not in config.toolsets or not provider.requires <= config.capabilities:
                continue
            for name, schema in provider.queries.items():
                registered[name] = bind(diagnosis_id, pair, config, provider, name, schema)
        yield registered
