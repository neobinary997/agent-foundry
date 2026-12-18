from uuid import uuid4

from pydantic import BaseModel

from opspilot.runtime import (
    Call,
    CheckpointStore,
    Context,
    Decision,
    Observation,
    Result,
    Runtime,
    Task,
    Tool,
    Verdict,
)

from .evidence import collect as collect
from .evidence import render as render
from .models import ACTIONS as ACTIONS
from .models import CHECK_LABELS as CHECK_LABELS
from .models import GAP_DETAILS as GAP_DETAILS
from .models import METRICS as METRICS
from .models import MIN_REQUESTS as MIN_REQUESTS
from .models import Action as Action
from .models import Evidence as Evidence
from .models import Finding as Finding
from .models import GapKind as GapKind
from .models import Phase as Phase
from .models import Replay as Replay
from .models import Report as Report
from .models import Snapshot as Snapshot
from .models import SourceFailure as SourceFailure
from .models import SqlPercentile as SqlPercentile
from .models import Window as Window
from .models import safe_event as safe_event


class Query(BaseModel):
    phase: Phase


async def replay(
    pair: Replay, *, diagnosis_id: str | None = None, store: CheckpointStore | None = None
) -> Report:
    incident = pair.incident
    task = Task(
        diagnosis_id=diagnosis_id or uuid4().hex,
        service=pair.target.key,
        objective="双窗基础指标回放",
        start=incident.start,
        end=incident.end,
    )
    # Replay the recorded aggregates intact. Never rescale counts or interpolate P99.
    windows: dict[Phase, Window] = {
        "baseline": Window(start=task.start - (task.end - task.start), end=task.start),
        "incident": Window(start=task.start, end=task.end),
    }

    async def plan(ctx: Context, tokens: int) -> Decision:
        if ctx.results:
            return Decision(input_tokens=0, output_tokens=0)
        return Decision(
            input_tokens=0,
            output_tokens=0,
            calls=tuple(
                Call(id=phase, name="snapshot", arguments={"phase": phase}) for phase in windows
            ),
        )

    async def read(query: Query) -> Observation:
        phase = query.phase
        items = collect(getattr(pair, phase), phase, windows[phase])
        return Observation(
            summary="，".join(item.summary for item in items),
            evidence_refs=tuple(item.evidence_id for item in items if item.value is not None),
        )

    def policy(ctx: Context, results: tuple[Result, ...]) -> Verdict:
        # Exhausting the replay samples does not establish a blocking point.
        return Verdict(progress=any(r.observation and r.observation.evidence_refs for r in results))

    state = await Runtime(plan, {"snapshot": Tool(Query, read)}, policy, store=store).run(task)
    evidence = []
    for phase, window in windows.items():
        result = state.results.get(phase)
        if result and result.status == "success":
            evidence.extend(collect(getattr(pair, phase), phase, window))
        else:
            evidence.extend(collect(getattr(pair, phase), phase, window, failed=True))
    report = render(task, evidence, state.stop_reason)
    report.target = pair.target
    for fact in report.evidence:
        fact.target = pair.target
        fact.source = f"{pair.target.service}.snapshot"
    report.update_summary(
        "\n".join([f"{pair.target.title.split(' · ')[0]}双窗回放：{report.outcome}", *report.gaps])
    )
    return report
