"""Bind read-only tools to a single investigation and its trusted catalog."""

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from functools import partial

from opspilot.config.catalog import Catalog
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
    Observation,
    Tool,
    ToolError,
)
from opspilot.runtime.executor import RegisteredTool
from opspilot.tools.readonly import QUERIES, PoolQuery, ReadOnlyTools


async def invoke(client: ClientSession, name: str, args: PoolQuery) -> Observation:
    params = args.model_dump(mode="json", exclude_none=True)
    item = await request(client, name, params, ToolEvidence)
    if (
        item.source != name
        or item.phase != args.window
        or item.target.service != args.service
        or (args.instance is not None and args.instance != item.instance)
    ):
        raise ToolError("unexpected evidence scope")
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


@asynccontextmanager
async def registry(
    diagnosis_id: str,
    pair: Replay,
    catalog: Catalog,
    loader: Callable[[Phase], Awaitable[Snapshot]] | None,
    extensions: Mapping[str, RegisteredTool] | None = None,
) -> AsyncIterator[dict[str, RegisteredTool]]:
    config = catalog.lookup(pair.target)
    tools = ReadOnlyTools(diagnosis_id, pair.model_copy(deep=True), loader=loader, catalog=catalog)
    async with tools.session() as client:
        registered: dict[str, RegisteredTool] = {
            name: Tool(schema, partial(invoke, client, name))
            for name, schema in QUERIES.items()
            if (name != "inspect_pool" or "pool" in config.capabilities)
            and (name != "query_gauge" or config.gauges)
        }
        registered["propose_hypothesis"] = Tool(Hypothesis, propose_hypothesis)
        if config.runbooks:
            registered["read_runbook"] = retrieval(config.runbooks)
        for name, extension in (extensions or {}).items():
            if name in registered or name in QUERIES or name == "read_runbook":
                raise ValueError("reserved tool name")
            registered[name] = extension
        yield registered
