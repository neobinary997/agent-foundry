from typing import Literal

from opspilot.runtime import Task

from .models import METRICS, MIN_REQUESTS, Evidence, GapCode, Phase, Report, Snapshot, Window


def collect(
    snapshot: Snapshot, phase: Phase, window: Window, failed: bool = False
) -> list[Evidence]:
    items = []
    captured = Window(start=snapshot.start, end=snapshot.end)
    for metric, statistic in METRICS.items():
        value = None if failed else getattr(snapshot, metric)
        items.append(
            Evidence(
                evidence_id=f"{phase}.{metric}",
                phase=phase,
                window=window,
                captured=captured,
                metric=metric,
                statistic=statistic,
                value=value,
                status="error" if failed else "missing" if value is None else "success",
                summary=f"{statistic}：{value if value is not None else '不可用'}",
            )
        )
    return items


def render(
    task: Task, evidence: list[Evidence], reason: str | None, *, confirmed: bool = False
) -> Report:
    gaps = [f"{item.evidence_id} 不可用" for item in evidence if item.status != "success"]
    codes: list[GapCode] = ["metric"] * len(gaps)
    if any(item.captured != item.window for item in evidence):
        codes.append("baseline_window")
        gaps.append("基线采集窗与回放窗不一致，仅展示原始统计值，请补采相邻等长基线")
    values = {item.evidence_id: item.value for item in evidence}
    for phase in ("baseline", "incident"):
        count = values[f"{phase}.requests"]
        if count is None or count < MIN_REQUESTS:
            codes.append("samples")
            gaps.append(f"{phase} 样本不足或未知，P99 不稳定")
    before, after = values["baseline.p99_ms"], values["incident.p99_ms"]
    slow_request = before is not None and after is not None and after > before and not confirmed
    if values["incident.error_rate"]:
        codes.append("errors")
        gaps.append("存在非 200 响应，需核对请求日志")
    failed = all(item.value is None for item in evidence)
    outcome: Literal["已定位阻塞点", "未发现显著异常", "证据不足", "调查失败"]
    outcome = "调查失败" if failed else "证据不足" if gaps or slow_request else "未发现显著异常"
    report = Report(
        diagnosis_id=task.diagnosis_id,
        execution_status="failed" if failed else "completed",
        stop_reason=reason,
        outcome=outcome,
        evidence=evidence,
        gaps=gaps,
        gap_codes=codes,
        summary="",
        checked=tuple(dict.fromkeys(item.phase for item in evidence if item.status == "success")),
    )
    if slow_request:
        report.add_gap("slow_request")
    if failed:
        report.add_gap("missing")
        if not confirmed:
            report.record_gap("handoff", "请人工接手，核对数据源可用性和采集时间窗")
    return report
