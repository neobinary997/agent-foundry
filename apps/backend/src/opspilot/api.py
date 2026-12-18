from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta

from fastapi import FastAPI, HTTPException
from sqlalchemy import Engine

from opspilot.diagnosis.replay import replay

from .catalog import DEFAULT_CATALOG, Catalog
from .diagnosis.investigate import offline
from .diagnosis.lab import load
from .diagnosis.models import Replay, Report, Snapshot, Window
from .diagnosis.report import Propose
from .queue import DiagnosisQueue
from .queue.worker import manual_runner
from .runtime import Limits
from .runtime.loop import Model
from .runtime.state import DEFAULT_LIMITS
from .sessions.http import create_app, install_errors
from .sessions.service import Identity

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
    queue: DiagnosisQueue | None = None,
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

    return create_app(
        engine,
        identities,
        diagnose=manual_runner(catalog, live_lab, loader, model, propose, can_generate),
        queue=queue,
        validate=validate,
        limits=limits,
        catalog=catalog,
    )
