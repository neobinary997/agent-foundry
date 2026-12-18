"""Run the L2 checks against a bounded MCP session, including offline replay."""

from collections.abc import Awaitable, Callable
from functools import partial

from pydantic import JsonValue, ValidationError

from opspilot.catalog import DEFAULT_CATALOG, DEFAULT_SERVICE, ORDERS, Catalog, Service, Target
from opspilot.integrations.tool_session import ClientSession, request
from opspilot.runtime import (
    Call,
    CheckpointStore,
    Context,
    Decision,
    IncompatibleCheckpoint,
    Limits,
    Observation,
    Result,
    Runtime,
    State,
    Task,
    Tool,
    ToolError,
    Verdict,
)
from opspilot.runtime.loop import Model
from opspilot.runtime.state import DEFAULT_LIMITS, MAX_LOG_SAMPLES

from .causes import Thresholds, analyze_causes
from .evidence import collect, render
from .models import (
    CHECK_LABELS,
    Finding,
    LockedReport,
    Phase,
    Replay,
    Report,
    Snapshot,
    VerifiedEvidence,
    Window,
)
from .observations import ToolEvidence
from .pool import PoolThresholds, assess_pool
from .readonly import QUERIES, PoolQuery, ReadOnlyTools
from .report import Propose, render_report
from .sql import sql_findings


def query(key: str, log_samples: int = DEFAULT_LIMITS.log_samples, target: Target = ORDERS) -> Call:
    args: dict[str, JsonValue] = {
        "service": target.service,
        "instance": target.instance,
        "window": "incident",
    }
    if key in ("baseline", "incident"):
        name = "query_metrics"
        args.update(window=key, metric_set="basic")
    elif key == "pool":
        name = "inspect_pool"
    else:
        name = "search_logs"
        args.update(event_type="pool" if key == "pool_logs" else key, limit=log_samples)
    return Call(id=key, name=name, arguments=args)


CHECKS = ("pool", "pool_logs", "slow_sql", "downstream")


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
            "item": item.model_dump(mode="json"),
            "purpose": purpose.get(key or "", "补查现场信号"),
        },
    )


def observations(results: tuple[Result, ...]) -> dict[str, ToolEvidence]:
    items: dict[str, ToolEvidence] = {}
    for r in results:
        if r.observation and (key := r.observation.data.get("check")) and isinstance(key, str):
            try:
                item = ToolEvidence.model_validate(r.observation.data.get("item"))
            except ValidationError as exc:
                raise IncompatibleCheckpoint("Invalid evidence in investigation history") from exc
            if key not in items or items[key].status != "success":
                items[key] = item
    return items


def pool_thresholds(config: Service) -> PoolThresholds:
    return PoolThresholds(wait_ms=config.wait_ms, acquire_ms=config.acquire_ms)


def evaluate(
    task: Task, items: dict[str, ToolEvidence], config: Service = DEFAULT_SERVICE
) -> tuple[Finding, ...]:
    if any(
        item.target != config.target or item.diagnosis_id != task.diagnosis_id
        for item in items.values()
    ):
        raise IncompatibleCheckpoint("foreign evidence")
    window = Window(start=task.start, end=task.end)
    evidence = [v for v in items.values() if v.phase == "incident" and v.window == window]
    pool = assess_pool(task.diagnosis_id, evidence, pool_thresholds(config))
    finding = None
    if pool.evidence_refs:
        finding = Finding(
            kind="pool_blocked" if pool.confirmed else "pool_timeout",
            conclusion=pool.summary,
            status="已确认" if pool.confirmed else "观察",
            evidence=tuple(
                VerifiedEvidence(
                    diagnosis_id=i.diagnosis_id, evidence_id=i.evidence_id, summary=i.summary
                )
                for i in evidence
                if i.evidence_id in pool.evidence_refs
            ),
            actions=("check_sql", "check_pool"),
        )
    thresholds = Thresholds(
        slow_ms=config.slow_ms, ratio=config.ratio, increase_ms=config.increase_ms
    )
    return sql_findings(task.diagnosis_id, window, items, thresholds) + analyze_causes(
        task.diagnosis_id, window, evidence, finding, thresholds=thresholds
    )


def policy(
    ctx: Context, results: tuple[Result, ...], *, config: Service = DEFAULT_SERVICE
) -> Verdict:
    old = observations(ctx.results)
    items = observations(ctx.results + results)
    pool = items.get("pool")
    pending = tuple(
        k
        for k in config.checks
        if k not in items
        and (
            k != "pool_logs"
            or not pool
            or not assess_pool(ctx.task.diagnosis_id, [pool], pool_thresholds(config)).confirmed
        )
    )
    if (
        items.get("incident")
        and items["incident"].values.get("error_rate") == 1
        and "downstream" in pending
    ):
        pending = ("downstream", *(k for k in pending if k != "downstream"))
    findings = evaluate(ctx.task, items, config)
    confirmed = any(f.status == "已确认" for f in findings)
    new = [k for k in items if old.get(k) != items[k] and items[k].status == "success"]
    details = "；".join(f.conclusion for f in findings) or "未确认阻塞点"
    return Verdict(
        progress=bool(new),
        pending_checks=pending,
        sufficient=confirmed and not pending,
        exhausted=not pending and not confirmed,
        assessment=f"新增核实项 {sorted(new)}，{details}",
    )


def fallback(ctx: Context, *, config: Service = DEFAULT_SERVICE) -> tuple[Call, ...]:
    return tuple(
        query(k, ctx.log_samples, config.target) for k in config.checks if k in ctx.pending_checks
    )[:1]


async def offline(ctx: Context, tokens: int, *, target: Target = ORDERS) -> Decision:
    return Decision(
        calls=(query(ctx.pending_checks[0], ctx.log_samples, target),),
        input_tokens=0,
        output_tokens=0,
    )


def bound_logs(call: Call, cap: int) -> Call:
    limit = call.arguments.get("limit")
    if call.name == "search_logs" and isinstance(limit, int) and cap < limit <= MAX_LOG_SAMPLES:
        return call.model_copy(update={"arguments": {**call.arguments, "limit": cap}})
    return call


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
    loader: Callable[[Phase], Awaitable[Snapshot]] | None = None,
) -> Report:
    config = catalog.lookup(pair.target)

    def objective(samples: int) -> str:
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
        if not ctx.pending_checks:
            return Decision(
                calls=(
                    query("baseline", target=pair.target),
                    query("incident", target=pair.target),
                ),
                input_tokens=0,
                output_tokens=0,
            )
        prompt_task = ctx.task.model_copy(update={"objective": objective(ctx.log_samples)})
        if model is offline:
            return await offline(ctx, tokens, target=pair.target)
        decision = await model(ctx.model_copy(update={"task": prompt_task}), tokens)
        # Only basic metrics populate the two windows. Single metrics cannot
        # satisfy any remaining L2 check and can consume the entire tool budget.
        calls = tuple(
            bound_logs(c, ctx.log_samples)
            for c in decision.calls
            if c.name != "query_metrics" or c.arguments.get("metric_set") == "basic"
        )
        return decision.model_copy(update={"calls": calls})

    tools = ReadOnlyTools(diagnosis_id, pair.model_copy(deep=True), loader=loader, catalog=catalog)
    async with tools.session() as client:
        registered = {
            name: Tool(schema, partial(invoke, client, name))
            for name, schema in QUERIES.items()
            if name != "inspect_pool" or "pool" in config.capabilities
        }
        state = await Runtime(
            plan,
            registered,
            partial(policy, config=config),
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


async def finish(
    pair: Replay,
    state: State,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    live: bool = False,
    propose: Propose | None = None,
    can_generate: Callable[[], bool] | None = None,
) -> Report:
    config = catalog.lookup(pair.target)
    task = state.task
    if task.service != pair.target.service or task.scope != (
        "" if pair.target == ORDERS else pair.target.key
    ):
        raise IncompatibleCheckpoint("checkpoint target mismatch")
    if (task.start, task.end) != (pair.incident.start, pair.incident.end):
        raise IncompatibleCheckpoint("checkpoint window mismatch")
    items = observations(tuple(state.history) + tuple(state.results.values()))
    for key, evidence in items.items():
        expected = pair.baseline if key == "baseline" else pair.incident
        if evidence.phase != ("baseline" if key == "baseline" else "incident") or (
            evidence.window.start,
            evidence.window.end,
        ) != (expected.start, expected.end):
            raise IncompatibleCheckpoint("Evidence window mismatch")
    facts = []
    for phase, src in (("baseline", pair.baseline), ("incident", pair.incident)):
        item = items.get(phase)
        start = task.start if phase == "incident" else task.start - (task.end - task.start)
        end = task.end if phase == "incident" else task.start
        try:
            snap = Snapshot.model_validate(
                {**(item.values if item else {}), "start": src.start, "end": src.end}
            )
        except ValidationError as exc:
            raise IncompatibleCheckpoint("Invalid checkpoint metrics") from exc
        status = item.values.get("request_status", item.status) if item else "error"
        samples = collect(
            snap,
            "incident" if phase == "incident" else "baseline",
            Window(start=start, end=end),
            status not in ("success", "empty"),
        )
        for sample in samples:
            sample.truncated = status == "truncated"
        facts.extend(samples)
    for fact in facts:
        fact.target = pair.target
        fact.source = (
            f"loki.{pair.target.service}.request" if live else f"{pair.target.service}.snapshot"
        )
    findings = evaluate(task, items, config)
    confirmed = any(f.status == "已确认" for f in findings)
    report = render(task, facts, state.stop_reason, confirmed=confirmed)
    report.target = pair.target
    report.findings = findings
    report.checked = tuple(
        key for key in CHECK_LABELS if key in items and items[key].status in ("success", "empty")
    )
    for item in items.values():
        status = item.values.get("request_status", item.status)
        match status:
            case "truncated" | "timeout" | "denied" | "error":
                report.add_gap(status)
    if confirmed:
        report.outcome = "已定位阻塞点"
        report.execution_status = "completed"
    if (
        "pool" in items
        and assess_pool(task.diagnosis_id, [items["pool"]], pool_thresholds(config)).confirmed
    ):
        report.record_gap("occupancy", "需核对同窗 SQL 耗时和连接占用时间")
    for key in ("pool", "slow_sql", "downstream"):
        if key not in config.capabilities:
            continue
        label = {"pool": "连接池", "slow_sql": "慢查询", "downstream": "下游调用"}[key]
        if (
            key not in items
            or items[key].status not in ("success", "empty")
            or (key == "pool" and items[key].status == "empty")
        ):
            report.record_gap(key, f"{label}缺少可复核证据，请补查同窗指标与日志")
    if findings and report.outcome == "未发现显著异常":
        report.record_gap("impact", "局部异常对整体请求的影响待核实")
    if state.stop_reason not in ("checks_exhausted", "evidence_sufficient", "fallback_finished"):
        report.execution_status = (
            "timeout"
            if state.stop_reason == "deadline_exceeded"
            else "cancelled"
            if state.stop_reason == "cancelled"
            else "failed"
        )
        report.mark_partial()
        report.record_gap("interrupted", f"调查中断：{state.stop_reason}，请人工复核未完成的检查")
    if report.outcome == "未发现显著异常" and report.gaps:
        report.outcome = "证据不足"
    locked = LockedReport(
        diagnosis_id=task.diagnosis_id,
        outcome=report.outcome,
        findings=findings,
        gaps=tuple(report.gaps),
    )
    if state.fallback or report.execution_status != "completed":
        propose = None
    rendered = await render_report(locked, propose, can_generate)
    report.used_template = rendered.used_template
    report.update_summary(rendered.summary)
    if state.fallback:
        report.summary = "本次已降级为固定检查流程。\n" + report.summary
    report.trace = state.events
    all_items = {
        r.observation.evidence_refs[0]: r.observation.data["item"]
        for r in (*state.history, *state.results.values())
        if r.observation and r.observation.evidence_refs and "item" in r.observation.data
    }
    report.observations = [data for data in all_items.values() if isinstance(data, dict)]
    return report
