"""Render rule-verified findings. The model selects facts and actions, never prose."""

from collections.abc import Awaitable, Callable
from typing import Literal, Self

from pydantic import Field, ValidationError, model_validator

from opspilot.runtime import ModelError
from opspilot.runtime.state import Value

type Action = Literal[
    "check_sql",
    "check_pool",
    "check_downstream",
    "check_metrics",
    "check_logs",
    "narrow_window",
    "check_source",
]
ACTIONS: dict[Action, str] = {
    "check_sql": "对照同窗慢查询与连接占用时间，核实两者是否相关。",
    "check_pool": "核对连接等待数和获取耗时，区分池满与请求受阻。",
    "check_downstream": "核对依赖调用耗时与超时记录，定位受影响的调用。",
    "check_metrics": "补采相邻等长窗口的请求量、错误率和 P99，核实变化。",
    "check_logs": "按实例和请求编号复核同窗慢请求日志，对照连接获取、SQL 和下游耗时。",
    "narrow_window": "缩短查询窗口，分段核对日志，避免从截断样例推算总量。",
    "check_source": "核对监控和日志数据源的可用性与读取权限，再复查原时间窗。",
}


class VerifiedEvidence(Value):
    diagnosis_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class Finding(Value):
    conclusion: str = Field(min_length=1)
    status: Literal["已确认", "待核实", "观察"]
    evidence: tuple[VerifiedEvidence, ...] = Field(min_length=1)
    actions: tuple[Action, ...] = Field(min_length=1)


class LockedReport(Value):
    diagnosis_id: str = Field(min_length=1)
    outcome: str = Field(min_length=1)
    findings: tuple[Finding, ...] = ()
    gaps: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_references(self) -> Self:
        seen: dict[str, VerifiedEvidence] = {}
        for finding in self.findings:
            for item in finding.evidence:
                if item.diagnosis_id != self.diagnosis_id:
                    raise ValueError("cross-diagnosis evidence")
                if seen.setdefault(item.evidence_id, item) != item:
                    raise ValueError("conflicting evidence for one id")
        return self


class Selection(Value):
    evidence_id: str
    action: Action


class Proposal(Value):
    diagnosis_id: str
    selections: tuple[Selection, ...]


class RenderedReport(Value):
    locked: LockedReport
    summary: str
    attempts: int
    used_template: bool


type Propose = Callable[[LockedReport, str | None], Awaitable[object]]


def _validate(report: LockedReport, proposal: Proposal) -> str | None:
    if proposal.diagnosis_id != report.diagnosis_id:
        return "只能引用本次诊断"
    if len(proposal.selections) != len(report.findings):
        return "按原顺序为每条判断选择一条证据和一个动作"
    for i, (finding, choice) in enumerate(
        zip(report.findings, proposal.selections, strict=True), 1
    ):
        if choice.evidence_id not in {item.evidence_id for item in finding.evidence}:
            return f"第 {i} 条判断只能引用其已核实证据"
        if choice.action not in finding.actions:
            return f"第 {i} 条判断的动作不在允许范围"
    return None


def _render(report: LockedReport, proposal: Proposal | None, attempts: int) -> RenderedReport:
    lines = [report.outcome]
    for index, finding in enumerate(report.findings):
        choice = proposal.selections[index] if proposal else None
        lines.append(f"【{finding.status}】{finding.conclusion}")
        # Highlight the selected observation without dropping other locked references.
        for item in finding.evidence:
            label = "重点观察" if choice and item.evidence_id == choice.evidence_id else "观察"
            lines.append(f"{label} [{item.evidence_id}] {item.summary}")
        action = choice.action if choice else finding.actions[0]
        lines.append(f"建议：{ACTIONS[action]}")
    lines.extend(f"证据缺口：{gap}" for gap in report.gaps)
    return RenderedReport(
        locked=report, summary="\n".join(lines), attempts=attempts, used_template=proposal is None
    )


async def render_report(
    locked: LockedReport,
    propose: Propose | None = None,
    can_generate: Callable[[], bool] | None = None,
) -> RenderedReport:
    """The caller checks the shared budget and charges each provider call, including retries."""
    attempts = 0
    feedback = None
    while locked.findings and propose and can_generate and attempts < 2 and can_generate():
        attempts += 1
        try:
            raw = await propose(locked, feedback)
        except (ModelError, TimeoutError):
            break
        try:
            proposal = Proposal.model_validate(raw)
        except ValidationError as error:
            kind = error.errors(include_input=False)[0]["type"]
            feedback = {
                "extra_forbidden": "禁止生成自由文本或修改判断，只能选择证据和动作",
                "literal_error": "动作必须来自动作库",
            }.get(kind, "请按诊断编号和逐条选择的结构返回")
            continue
        feedback = _validate(locked, proposal)
        if feedback is None:
            return _render(locked, proposal, attempts)
    return _render(locked, None, attempts)
