"""Assemble the authorized report from a completed or recovered investigation."""

from collections.abc import Callable

from pydantic import ValidationError

from opspilot.config.catalog import DEFAULT_CATALOG, ORDERS, Catalog
from opspilot.evidence.hypotheses import supported
from opspilot.evidence.metrics import collect, render
from opspilot.evidence.models import (
    CHECK_LABELS,
    LockedReport,
    Replay,
    Report,
    Snapshot,
    Window,
)
from opspilot.evidence.observations import observations
from opspilot.reports.render import Propose, render_report
from opspilot.rules.evaluate import evaluate, pool_thresholds
from opspilot.rules.pool import assess_pool
from opspilot.runtime import (
    IncompatibleCheckpoint,
    State,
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
    hypothesis = supported(task, pair, tuple(state.history))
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
    report.hypothesis = hypothesis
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
    if hypothesis and report.outcome == "未发现显著异常":
        report.outcome = "证据不足"
    if findings and report.outcome == "未发现显著异常":
        report.record_gap("impact", "局部异常对整体请求的影响待核实")
    if state.stop_reason not in (
        "checks_exhausted",
        "evidence_sufficient",
        "fallback_finished",
        "model_finished",
    ):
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
    if hypothesis:
        report.summary += f"\n待核实假设（非正式结论）：{hypothesis.explanation} [证据 {', '.join(hypothesis.evidence_ids)}]"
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
