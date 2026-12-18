"""Shared, read-only formatting for reports and group cards."""

from zoneinfo import ZoneInfo

from opspilot.diagnosis.models import ACTIONS, GAP_DETAILS, Evidence, Report, Window

BEIJING = ZoneInfo("Asia/Shanghai")
LABELS = {"requests": "请求总数", "error_rate": "非 200 响应占比", "p99_ms": "请求耗时 P99"}
TITLES = {
    "completed": "诊断完成",
    "partial": "初诊部分完成",
    "failed": "诊断失败",
    "timeout": "诊断超时",
    "cancelled": "诊断取消",
}


def period(window: Window) -> str:
    start, end = (v.astimezone(BEIJING) for v in (window.start, window.end))
    finish = "%H:%M:%S" if start.date() == end.date() else "%Y-%m-%d %H:%M:%S"
    return f"{start:%Y-%m-%d %H:%M:%S} 至 {end.strftime(finish)}"


def value(item: Evidence) -> str:
    if item.status != "success" or item.value is None:
        return "采集失败" if item.status == "error" else "数据缺失"
    if item.metric == "error_rate":
        return f"{item.value:.2%}"
    if item.metric == "p99_ms":
        return f"{item.value:g} ms"
    return f"{item.value:g}"


def comparisons(report: Report) -> list[tuple[str, str, str]]:
    values = {(e.phase, e.metric): value(e) for e in report.evidence}
    return [
        (label, values.get(("baseline", key), "—"), values.get(("incident", key), "—"))
        for key, label in LABELS.items()
    ]


def pool_facts(report: Report) -> list[str]:
    for obs in report.observations:
        if (
            obs.get("source") != "inspect_pool"
            or obs.get("status") != "success"
            or obs.get("phase") != "incident"
            or obs.get("diagnosis_id") != report.diagnosis_id
        ):
            continue
        data = obs.get("values")
        if isinstance(data, dict):
            return [
                f"{name} {number:g}"
                for key, name in (
                    ("active", "活跃连接峰值"),
                    ("max", "连接池上限"),
                    ("pending", "等待峰值"),
                    ("timeouts", "获取超时次数"),
                )
                if isinstance(number := data.get(key), (int, float))
            ]
    return []


SIGNALS = {
    "pool_blocked": "连接获取受阻",
    "pool_timeout": "连接获取超时",
    "downstream_timeout": "下游调用超时",
    "slow_sql": "绝对慢查询",
    "sql_degradation": "SQL 性能退化",
    "sql_insufficient": "SQL 基线可信度不足",
}
GAP_LABELS = {
    "slow_sql": "慢 SQL 未核实",
    "sql": "SQL 数据不足",
    "pool": "连接池数据不足",
    "downstream": "下游调用数据不足",
    "occupancy": "SQL 与连接占用的关系待核实",
    "errors": "需复核异常请求日志",
    "baseline_window": "基线不足",
    "samples": "样本不足",
    "metric": "部分指标不可用",
    "impact": "局部异常影响待核实",
}


def visible_gaps(report: Report) -> list[tuple[str, str]]:
    visible = []
    for i, gap in enumerate(report.gaps):
        code: str = report.gap_codes[i] if len(report.gap_codes) == len(report.gaps) else "legacy"
        if code == "legacy":
            # Only untyped historical records need the old display conventions.
            if gap.startswith("调查中断") or (
                report.observations and "上升，需补查连接池、SQL 与下游调用" in gap
            ):
                continue
            code = next(
                (
                    key
                    for prefix, key in (
                        ("慢查询缺少", "slow_sql"),
                        ("SQL", "sql"),
                        ("连接池缺少", "pool"),
                        ("下游调用缺少", "downstream"),
                        ("需核对同窗 SQL", "occupancy"),
                        ("存在非 200", "errors"),
                        ("基线", "baseline_window"),
                    )
                    if gap.startswith(prefix)
                ),
                code,
            )
        if code != "interrupted":
            visible.append((code, gap))
    return visible


def gaps(report: Report) -> list[str]:
    result = []
    for _, gap in visible_gaps(report):
        for key, label in LABELS.items():
            gap = gap.replace(key, label)
        result.append(
            gap.replace("baseline.", "基线窗 · ")
            .replace("incident.", "故障窗 · ")
            .replace("baseline ", "基线窗")
            .replace("incident ", "故障窗")
        )
    return list(dict.fromkeys(result))


def interruption(report: Report) -> str:
    if report.execution_status == "completed":
        return ""
    reason = {
        "deadline_exceeded": "超过调查期限",
        "budget_exhausted": "执行预算耗尽",
        "cancelled": "调查已取消",
    }.get(report.stop_reason or "", "未完成必要采集")
    return f"调查受阻：{reason}，请人工接手未完成的检查。"


def suggestions(report: Report) -> list[str]:
    actions = list(dict.fromkeys(ACTIONS[f.actions[0]] for f in report.findings))
    return [*actions, *report.follow_up]


def facts(report: Report) -> list[str]:
    lines: list[str] = [report.outcome]
    for finding in report.findings:
        # Never copy request identifiers, raw samples or free-form explanations to a group.
        signal = SIGNALS.get(finding.kind)
        if finding.kind == "unknown":
            signal = next((s for s in SIGNALS.values() if s in finding.conclusion), None)
        if signal:
            lines.append(f"{finding.status} · {signal}")
    lines.append("\n【关键指标】基线 → 故障窗")
    lines.extend(f"{label}：{before} → {after}" for label, before, after in comparisons(report))
    if pool := pool_facts(report):
        lines.append(" · ".join(pool))
    if report.check_summary:
        lines.append(report.check_summary)
    missing = visible_gaps(report)
    if missing:
        checks = list(dict.fromkeys(GAP_LABELS[code] for code, _ in missing if code in GAP_LABELS))
        checks.extend(GAP_DETAILS[kind][0] for kind in report.gap_kinds)
        lines.append("\n【待核实】" + ("；".join(checks) or "请查看报告中的证据缺口"))
    if warning := interruption(report):
        lines.append(warning)
    lines.extend("建议：" + x for x in suggestions(report))
    return lines
