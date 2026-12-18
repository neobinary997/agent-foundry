from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta

from fastapi import FastAPI, HTTPException
from sqlalchemy import Engine

from opspilot.diagnosis.replay import replay

from .catalog import DEFAULT_CATALOG, Catalog
from .diagnosis.investigate import investigate, offline
from .diagnosis.lab import load
from .diagnosis.models import Phase, Replay, Report, ScopedWindow, Snapshot, Window
from .diagnosis.report import Propose
from .runtime import Limits
from .runtime.loop import Model
from .runtime.state import DEFAULT_LIMITS
from .sessions.http import create_app, install_errors
from .sessions.service import Identity
from .storage import DatabaseStore

app = FastAPI(title="OpsPilot")
install_errors(app)


@app.post("/diagnoses/replay")
async def replay_orders(pair: Replay) -> Report:
    """提交 orders.jsonl 的基线和故障两行。回放窗等长，captured 保留实际采集时间。"""
    if not any(entry.target == pair.target for entry in DEFAULT_CATALOG.entries):
        raise HTTPException(403, "Service unavailable")
    return await replay(pair)


def diagnostic_app(
    engine: Engine,
    identities: Mapping[str, Identity],
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    live_lab: bool = False,
    limits: Limits = DEFAULT_LIMITS,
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

            before, after = pair.baseline, pair.incident
            if before.end != after.start or before.end - before.start != after.end - after.start:
                raise HTTPException(422, "live windows must be adjacent and equal in length")

    async def run(pair: Replay, *, diagnosis_id: str, store: DatabaseStore) -> Report:
        async def source(phase: Phase) -> Snapshot:
            row = pair.baseline if phase == "baseline" else pair.incident
            return await loader(ScopedWindow(target=pair.target, start=row.start, end=row.end))

        return await investigate(
            pair,
            diagnosis_id=diagnosis_id,
            store=store,
            catalog=catalog,
            limits=store.limits,
            loader=source if live_lab else None,
            model=model,
            propose=propose,
            can_generate=can_generate,
        )

    return create_app(
        engine, identities, diagnose=run, validate=validate, limits=limits, catalog=catalog
    )
