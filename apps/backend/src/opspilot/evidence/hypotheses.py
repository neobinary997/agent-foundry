"""Keep tentative model explanations separate from verified findings."""

from pydantic import ValidationError

from opspilot.runtime import IncompatibleCheckpoint, Observation, Result, Task

from .models import Hypothesis as Hypothesis
from .models import Replay
from .observations import ToolEvidence


async def propose_hypothesis(proposal: Hypothesis) -> Observation:
    return Observation(
        summary="候选假设待核对", data={"proposal": proposal.model_dump(mode="json")}
    )


def supported(task: Task, pair: Replay, history: tuple[Result, ...]) -> Hypothesis | None:
    available: dict[str, ToolEvidence] = {}
    for result in history:
        obs = result.observation
        if not obs or result.status != "success":
            continue
        if result.name == "propose_hypothesis":
            try:
                proposal = Hypothesis.model_validate(obs.data.get("proposal"))
            except ValidationError as exc:
                raise IncompatibleCheckpoint("Invalid hypothesis") from exc
            if all(ref in available for ref in proposal.evidence_ids) and any(
                available[ref].phase == "incident" for ref in proposal.evidence_ids
            ):
                return proposal
        if "item" not in obs.data:
            continue
        try:
            item = ToolEvidence.model_validate(obs.data["item"])
        except ValidationError as exc:
            raise IncompatibleCheckpoint("Invalid evidence") from exc
        window = pair.incident if item.phase == "incident" else pair.baseline
        if (
            item.target != pair.target
            or item.diagnosis_id != task.diagnosis_id
            or item.instance != pair.target.instance
            or item.source != result.name
            or obs.evidence_refs != (item.evidence_id,)
            or item.window.end != window.end
            or item.window.start != window.start
        ):
            raise IncompatibleCheckpoint("Evidence window mismatch or foreign evidence")
        if item.status == "success" and item.values and not item.truncated:
            available[item.evidence_id] = item
    return None
