"""Score normalized records after replay. None denotes a non-applicable denominator."""

from .contracts import Answer, Run, Trial


class Score(Trial):
    fallback: bool
    hit: bool | None
    false_alarm: bool | None
    correct_abstention: bool | None
    supported: int | None
    statements: int | None
    reasons: tuple[str, ...]


def score(answer: Answer, run: Run) -> Score:
    if run.case_id != answer.case_id:
        raise ValueError("answer belongs to a different case")
    reasons: list[str] = []
    if run.status != "completed":
        reasons.append(run.status)
    if answer.forbidden & run.inferences:
        reasons.append("forbidden_inference")
    if run.outcome != answer.expected:
        reasons.append("wrong_outcome")
    hit = refusal = alarm = None
    if answer.expected == "locate":
        matches = [(t, c) for t in answer.targets for c in run.claims if c.direction == t.direction]
        if not matches:
            reasons.append("wrong_direction")
        elif not any(t.required <= c.citations.keys() for t, c in matches):
            reasons.append("missing_evidence")
        elif not any(
            t.required <= c.citations.keys() and t.actions & c.actions for t, c in matches
        ):
            reasons.append("missing_action")
        hit = not reasons
    elif answer.expected == "abstain":
        if run.claims or not run.checked or not run.gaps or not answer.follow_up & run.actions:
            reasons.append("incomplete_abstention")
        refusal = not reasons
    else:
        alarm = bool(run.claims or run.outcome == "locate" or answer.forbidden & run.inferences)
        if alarm:
            reasons.append("false_alarm")
    return Score(
        version=1,
        case_id=run.case_id,
        arm=run.arm,
        repeat=run.repeat,
        fallback=run.fallback,
        hit=hit,
        false_alarm=alarm,
        correct_abstention=refusal,
        supported=None if run.review is None else sum(run.review),
        statements=None if run.review is None else len(run.review),
        reasons=tuple(reasons),
    )
