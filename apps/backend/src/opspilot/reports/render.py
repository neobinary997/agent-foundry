"""Render rule-verified findings. The model selects facts and actions, never prose."""

from collections.abc import Awaitable, Callable

from pydantic import ValidationError

from opspilot.evidence.models import ACTIONS as ACTIONS
from opspilot.evidence.models import Action as Action
from opspilot.evidence.models import Finding as Finding
from opspilot.evidence.models import LockedReport as LockedReport
from opspilot.evidence.models import VerifiedEvidence as VerifiedEvidence
from opspilot.runtime import ModelError
from opspilot.runtime.state import Value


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
