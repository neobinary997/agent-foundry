"""Read-only report pages and proactive incident notifications."""

from collections.abc import Callable
from html import escape
from typing import Annotated, Protocol

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from opspilot.diagnosis.replay import Replay, Report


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
        rows = "".join(
            f"<tr><td>{escape(item.evidence_id)}</td><td>{escape(item.source)}</td>"
            f"<td>{item.captured.start.isoformat()}<br>{item.captured.end.isoformat()}</td>"
            f"<td>{escape(item.summary)} · {item.status}</td></tr>"
            for item in report.evidence
        )
        incident = record.pair.incident
        return HTMLResponse(
            f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>订单服务 · 诊断报告</title>
<style>
body{{max-width:68rem;margin:3rem auto;padding:0 1rem;color:#1a3040;font:1rem/1.7 system-ui}}
h1{{color:#006c64}} header{{border-bottom:2px solid #006c64;padding-bottom:1rem}}
pre{{white-space:pre-wrap;background:#f2f7fa;padding:1rem;font:inherit}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:.7rem;border-bottom:1px solid #cedbe0}}
body,td{{overflow-wrap:anywhere}}section{{overflow:auto}}
</style>
<header>orders · {escape(record.diagnosis_id)} · {report.execution_status}
<h1>{report.outcome}</h1>
故障窗 UTC · {incident.start.isoformat()} 至 {incident.end.isoformat()}</header>
<h2>结论与排查建议</h2><pre>{escape(report.summary)}</pre>
<h2>双窗证据</h2><section><table><thead><tr><th>引用</th><th>来源</th>
<th>采集时间 UTC</th><th>观测与状态</th></tr></thead><tbody>{rows}</tbody></table></section>
</html>""",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer",
            },
        )
