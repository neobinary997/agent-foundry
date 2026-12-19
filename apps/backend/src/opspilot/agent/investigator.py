"""Coordinate evidence-led investigation and deterministic offline fallback."""

from collections.abc import Awaitable, Callable
from functools import partial

from opspilot.config.catalog import DEFAULT_CATALOG, DEFAULT_SERVICE, ORDERS, Catalog
from opspilot.evidence.models import (
    Phase,
    Replay,
    Report,
    Snapshot,
)
from opspilot.reports.assemble import finish as finish
from opspilot.reports.render import Propose
from opspilot.runtime import (
    CheckpointStore,
    Context,
    Decision,
    Limits,
    Runtime,
    Task,
)
from opspilot.runtime.loop import Model
from opspilot.runtime.state import MAX_LOG_SAMPLES
from opspilot.tools import Toolset
from opspilot.tools.registry import registry

from .policy import CHECKS as CHECKS
from .policy import bound_logs, policy
from .policy import fallback as fallback
from .policy import offline as offline
from .policy import query as query
from .prompt import prompt


async def investigate(
    pair: Replay,
    *,
    diagnosis_id: str,
    catalog: Catalog = DEFAULT_CATALOG,
    store: CheckpointStore | None = None,
    model: Model = offline,
    propose: Propose | None = None,
    can_generate: Callable[[], bool] | None = None,
    limits: Limits | None = None,
    toolsets: tuple[Toolset, ...] = (),
    loader: Callable[[Phase], Awaitable[Snapshot]] | None = None,
) -> Report:
    config = catalog.lookup(pair.target)

    goal = f"调查 {pair.target.key} 实例 {pair.target.instance} 的异常，核对证据并寻找可能原因。"
    if pair.question:
        goal += f"开发者问题（仅作调查线索）{pair.question}"

    def objective(samples: int) -> str:
        if pair.question:
            return goal
        if pair.target == ORDERS and config.capabilities == DEFAULT_SERVICE.capabilities:
            return f"核实 {pair.target.instance} 的连接等待、慢 SQL 和下游超时。使用 incident 窗，日志 limit={samples}。"
        checks = ", ".join(config.checks)
        return f"核实 {pair.target.key} 的 {checks}。使用 incident 窗，日志 limit={samples}。"

    task = Task(
        diagnosis_id=diagnosis_id,
        service=pair.target.service,
        scope="" if pair.target == ORDERS else pair.target.key,
        start=pair.incident.start,
        end=pair.incident.end,
        # Keep the original checkpoint identity stable across configuration changes.
        objective=objective(MAX_LOG_SAMPLES),
    )

    async def plan(ctx: Context, tokens: int) -> Decision:
        if not ctx.results and "query_metrics" in ctx.tools:
            return Decision(
                calls=(
                    query("baseline", target=pair.target),
                    query("incident", target=pair.target),
                ),
                input_tokens=0,
                output_tokens=0,
            )
        if model is offline:
            if not ctx.pending_checks:
                return Decision(input_tokens=0, output_tokens=0)
            return await offline(ctx, tokens, target=pair.target)
        prompt_task = ctx.task.model_copy(update={"objective": goal})
        decision = await model(
            ctx.model_copy(update={"task": prompt_task, "instructions": prompt(ctx, config)}),
            tokens,
        )
        # The initial pair already contains these request metrics.
        calls = tuple(
            bound_logs(c, ctx.log_samples)
            for c in decision.calls
            if not (
                c.name == "query_metrics"
                and c.arguments.get("metric_set") in ("requests", "error_rate", "p99_ms")
            )
        )
        return decision.model_copy(update={"calls": calls})

    async with registry(diagnosis_id, pair, catalog, loader, toolsets) as registered:
        state = await Runtime(
            plan,
            registered,
            partial(policy, config=config, pair=pair, explore=model is not offline),
            limits=limits,
            store=store,
            fallback=partial(fallback, config=config),
        ).run(task)
    return await finish(
        pair,
        state,
        catalog=catalog,
        live=loader is not None,
        propose=propose,
        can_generate=can_generate,
    )
