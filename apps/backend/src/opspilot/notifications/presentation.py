"""Shared, read-only formatting for reports and group cards."""

from zoneinfo import ZoneInfo

from opspilot.diagnosis.replay import Evidence, Report, Window
from opspilot.diagnosis.report import ACTIONS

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


def gaps(report: Report) -> list[str]:
    result = []
    for gap in report.gaps:
        if gap.startswith("调查中断") or (
            report.observations and "上升，需补查连接池、SQL 与下游调用" in gap
        ):
            continue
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
    return actions or ([ACTIONS["check_metrics"]] if report.gaps else [])
