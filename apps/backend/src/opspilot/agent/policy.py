"""Combine optional specialist checks with open-ended evidence collection."""

from pydantic import JsonValue

from opspilot.config.catalog import DEFAULT_SERVICE, ORDERS, Service, Target
from opspilot.evidence.hypotheses import supported
from opspilot.evidence.models import (
    Replay,
)
from opspilot.evidence.observations import observations
from opspilot.rules.evaluate import evaluate, pool_thresholds
from opspilot.rules.pool import assess_pool
from opspilot.runtime import (
    Call,
    Context,
    Decision,
    Result,
    Verdict,
)
from opspilot.runtime.state import DEFAULT_LIMITS, MAX_LOG_SAMPLES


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


def policy(
    ctx: Context,
    results: tuple[Result, ...],
    *,
    config: Service = DEFAULT_SERVICE,
    pair: Replay,
    explore: bool,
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
    hypothesis = supported(ctx.task, pair, ctx.results + results)
    extra = any(
        r.status == "success"
        and not r.cached
        and r.observation
        and (
            r.name == "read_runbook"
            or (
                r.name != "propose_hypothesis"
                and not r.observation.data.get("check")
                and not r.observation.data.get("request_sample")
                and isinstance(item := r.observation.data.get("item"), dict)
                and item.get("status") == "success"
            )
        )
        for r in results
    )
    details = "；".join(f.conclusion for f in findings) or "未确认阻塞点"
    return Verdict(
        progress=bool(new or extra or hypothesis),
        pending_checks=pending,
        sufficient=confirmed and not pending,
        exhausted=bool(hypothesis) or (not explore and not pending and not confirmed),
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
