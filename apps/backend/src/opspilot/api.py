from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta

from fastapi import FastAPI, HTTPException
from sqlalchemy import Engine

from .diagnosis.investigate import investigate, offline
from .diagnosis.lab import load
from .diagnosis.replay import Phase, Replay, Report, Snapshot, Window, replay
from .diagnosis.report import Propose
from .runtime import CheckpointStore
from .runtime.loop import Model
from .sessions import Identity, create_app

app = FastAPI(title="OpsPilot")


@app.post("/diagnoses/replay")
async def replay_orders(pair: Replay) -> Report:
    """提交 orders.jsonl 的基线和故障两行。回放窗等长，captured 保留实际采集时间。"""
    return await replay(pair)


def diagnostic_app(
    engine: Engine,
    identities: Mapping[str, Identity],
    *,
    live_lab: bool = False,
    loader: Callable[[Window], Awaitable[Snapshot]] = load,
    model: Model = offline,
    propose: Propose | None = None,
    can_generate: Callable[[], bool] | None = None,
) -> FastAPI:
    """Authenticated service. Only the explicitly enabled lab can read localhost."""

    def validate(pair: Replay) -> None:
        if live_lab:
            # Never accept caller-supplied observations as live evidence.
            for row in (pair.baseline, pair.incident):
                if row.model_fields_set - {"start", "end"}:
                    raise HTTPException(422, "lab accepts only window boundaries")
                if row.end - row.start > timedelta(hours=1):
                    raise HTTPException(422, "window exceeds one hour")

    async def run(pair: Replay, *, diagnosis_id: str, store: CheckpointStore) -> Report:
        async def source(phase: Phase) -> Snapshot:
            row = pair.baseline if phase == "baseline" else pair.incident
            return await loader(Window(start=row.start, end=row.end))

        return await investigate(
            pair,
            diagnosis_id=diagnosis_id,
            store=store,
            loader=source if live_lab else None,
            model=model,
            propose=propose,
            can_generate=can_generate,
        )

    return create_app(engine, identities, diagnose=run, validate=validate)
