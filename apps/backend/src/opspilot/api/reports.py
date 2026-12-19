"""Authenticated read-only report pages."""

from collections.abc import Callable
from html import escape
from typing import Annotated, Protocol

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from opspilot.evidence.models import Replay, Report, Window
from opspilot.reports.presentation import (
    LABELS,
    TITLES,
    comparisons,
    gaps,
    interruption,
    period,
    pool_facts,
    suggestions,
    value,
)


def _list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(x)}</li>" for x in items) + "</ul>"


def _body(report: Report, incident: Window) -> str:
    metrics = "".join(
        f"<tr><th>{label}</th><td>{before}</td><td><b>{after}</b></td></tr>"
        for label, before, after in comparisons(report)
    )
    findings = "".join(
        f"<p><strong>{f.status}</strong>　{escape(f.conclusion)}</p>" for f in report.findings
    )
    details = "".join(
        f"<li>{escape(item.evidence_id)} · {escape(item.summary)}</li>"
        for f in report.findings
        for item in f.evidence
    )
    if hypothesis := report.hypothesis:
        findings += f"<h2>待核实假设</h2><p>{escape(hypothesis.explanation)}</p>"
        details += "".join(
            f"<li>{escape(str(item['evidence_id']))} · {escape(str(item['summary']))}</li>"
            for item in report.observations
            if item.get("evidence_id") in hypothesis.evidence_ids
            and item.get("diagnosis_id") == report.diagnosis_id
            and "summary" in item
        )
    rows = "".join(
        f'<tr data-id="{escape(item.evidence_id)}"><th>{"基线" if item.phase == "baseline" else "故障"} · {escape(LABELS.get(item.metric, item.metric))}</th>'
        f'<td>{escape(item.source)}</td><td><time datetime="{item.captured.start.isoformat()}">{period(item.captured)}</time></td>'
        f"<td>{value(item)}</td></tr>"
        for item in report.evidence
    )
    warning = interruption(report)
    missing = gaps(report)
    actions = suggestions(report)
    return f"""
<header>{escape(report.target.title)}　<span>{TITLES[report.execution_status]}</span>
<h1>{report.outcome}</h1>
故障窗 · 北京时间 {period(incident)}
<div class="meta">诊断编号　{escape(report.diagnosis_id)}</div></header>
{f"<aside>{warning}</aside>" if warning else ""}
{"<aside>模型调查已降级为固定检查流程。</aside>" if any(e.kind == "fallback" for e in report.trace) else ""}
{findings}
{f"<p>{escape(report.check_summary)}</p>" if report.check_summary else ""}
<p>{"　·　".join(pool_facts(report))}</p>
<h2>关键指标</h2>
<table><thead><tr><th>指标</th><th>基线窗</th><th>故障窗</th></tr></thead><tbody>{metrics}</tbody></table>
{"<h2>下一步建议</h2>" + _list(actions) if actions else ""}
{"<h2>待核实</h2>" + _list(missing) if missing else ""}
<details><summary>双窗证据与引用</summary><section><table><thead><tr><th>指标</th><th>来源</th>
<th>采集时间（北京时间）</th><th>观测结果</th></tr></thead><tbody>{rows}</tbody></table></section>
<ul>{details}</ul></details>"""


class _Record(Protocol):
    diagnosis_id: str
    pair: Replay
    report: Report | None


def install(app: FastAPI, get_record: Callable[..., _Record]) -> None:
    @app.get("/reports/{key}", response_class=HTMLResponse)
    def report_page(record: Annotated[_Record, Depends(get_record)]) -> HTMLResponse:
        report = record.report
        if report is None or report.diagnosis_id != record.diagnosis_id:
            raise HTTPException(404, "Report unavailable")
        return render_page(report, record.pair.incident)


def render_page(report: Report, incident: Window, *, demo: bool = False) -> HTMLResponse:
    notice = (
        "<nav>OpsPilot　·　本地演示　 /　订单服务开发快照　 /　离线固定检查</nav>" if demo else ""
    )
    return HTMLResponse(
        f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{escape(report.target.title)} · 诊断报告</title>
<style>
nav{{background:#123449;color:white;padding:.8rem 1.1rem;border-radius:.5rem;margin-bottom:2rem}}
body{{max-width:68rem;margin:3rem auto;padding:0 1rem;color:#1a3040;font:1rem/1.7 system-ui}}
h1{{color:#006c64}} header{{border-bottom:2px solid #006c64;padding-bottom:1rem}}
span,strong,b{{color:#006c64}}span{{padding:.3rem .7rem;border-radius:1rem;background:#e2f5ef}}
aside{{padding:1rem;border-left:4px solid #b76809;background:#fff5df;margin:1.2rem 0}}
.meta{{font-size:.85rem;color:#526679}}h2,details{{margin-top:2rem;font-size:1.2rem}}
summary{{cursor:pointer;font-weight:600}}details table,details ul{{font-size:.9rem}}
th{{font-weight:500}}thead{{background:#edf5f6}}li{{margin:.4rem 0}}
@media(max-width:600px){{body{{margin:1rem auto}}h1{{font-size:1.6rem}}section table{{min-width:40rem}}}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:.7rem;border-bottom:1px solid #cedbe0}}
body,td{{overflow-wrap:anywhere}}section{{overflow:auto}}
</style>
{notice}{_body(report, incident)}
</html>""",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
            "Referrer-Policy": "no-referrer",
        },
    )
