"""Compose webhook routes and the background service lifespan."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import FastAPI
from sqlalchemy import Engine

from opspilot.api.application import diagnostic_app
from opspilot.config.catalog import Catalog
from opspilot.evidence.models import Snapshot, Window
from opspilot.queue import DiagnosisQueue
from opspilot.runtime import Limits
from opspilot.runtime.loop import Model
from opspilot.sessions import Identity

from .lifecycle import Alert
from .webhook import install


class AlertService(Protocol):
    catalog: Catalog
    engine: Engine
    queue: DiagnosisQueue
    model: Model
    limits: Limits
    loader: Callable[[Window], Awaitable[Snapshot]]

    async def receive(self, alerts: list[Alert]) -> None: ...
    async def serve(self) -> None: ...


def create_app(pipeline: AlertService, token: str, identities: Mapping[str, Identity]) -> FastAPI:
    app = diagnostic_app(
        pipeline.engine,
        identities,
        live_lab=True,
        catalog=pipeline.catalog,
        model=pipeline.model,
        queue=pipeline.queue,
        limits=pipeline.limits,
        loader=pipeline.loader,
    )
    install(
        app,
        source="lab-alertmanager",
        token=token,
        routes={entry.target.key: entry.receiver for entry in pipeline.catalog.entries},
        catalog=pipeline.catalog,
        receive=pipeline.receive,
    )

    sessions_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with sessions_lifespan(app), asyncio.TaskGroup() as group:
            service = group.create_task(pipeline.serve())
            yield
            service.cancel()

    app.router.lifespan_context = lifespan
    return app
