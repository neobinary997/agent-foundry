import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBasic,
    HTTPBasicCredentials,
    HTTPBearer,
)
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from opspilot.api.reports import install
from opspilot.config.catalog import DEFAULT_CATALOG, Catalog
from opspilot.diagnosis.replay import replay
from opspilot.evidence.models import Replay
from opspilot.infrastructure import log_event
from opspilot.queue import DiagnosisQueue
from opspilot.runtime import Limits
from opspilot.runtime.state import DEFAULT_LIMITS
from opspilot.sessions.service import (
    Ask,
    Diagnose,
    Forbidden,
    Identity,
    Record,
    SessionService,
    Start,
)
from opspilot.storage import Conflict, Unavailable


def install_errors(app: FastAPI) -> None:
    async def handle_error(request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, RequestValidationError):
            log_event("unassigned", "request", error="validation")
            return JSONResponse({"detail": "Invalid request"}, status_code=422)
        if isinstance(error, SQLAlchemyError):
            log_event("unassigned", "database", error="dependency")
            return JSONResponse({"detail": "database unavailable"}, status_code=503)
        log_event(
            "unassigned",
            "session",
            error="conflict" if isinstance(error, Conflict) else "validation",
        )
        status = (
            403 if isinstance(error, Forbidden) else 404 if isinstance(error, Unavailable) else 409
        )
        return JSONResponse({"detail": str(error)}, status_code=status)

    for problem in (Conflict, Unavailable, Forbidden, RequestValidationError, SQLAlchemyError):
        app.add_exception_handler(problem, handle_error)


def create_app(
    engine: Engine,
    identities: Mapping[str, Identity],
    diagnose: Diagnose = replay,
    *,
    catalog: Catalog = DEFAULT_CATALOG,
    limits: Limits = DEFAULT_LIMITS,
    queue: DiagnosisQueue | None = None,
    validate: Callable[[Replay], None] | None = None,
) -> FastAPI:
    service = SessionService(engine, diagnose, limits, catalog, queue)

    return session_app(service, identities, validate)


def session_app(
    service: SessionService,
    identities: Mapping[str, Identity],
    validate: Callable[[Replay], None] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with asyncio.TaskGroup() as group:
            task = group.create_task(service.serve())
            yield
            task.cancel()

    app = FastAPI(title="OpsPilot", lifespan=lifespan)

    install_errors(app)

    def authenticate(
        auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
    ) -> Identity:
        identity = identities.get(auth.credentials)
        if not identity:
            raise HTTPException(401, "Unknown identity")
        return identity

    User = Annotated[Identity, Depends(authenticate)]

    @app.get("/diagnoses/{key}")
    def get_record(key: str, user: User) -> Record:
        return service.get_record(key, user)

    async def start(data: Start, user: Identity, parent: str | None = None) -> Record:
        data.authorize(user, service.catalog)
        if validate:
            validate(data.pair)
        return await service.start(data, user, parent)

    @app.post("/diagnoses")
    async def create(data: Start, user: User) -> Record:
        return await start(data, user)

    @app.post("/diagnoses/{key}/retry")
    async def rediagnose(key: str, data: Start, user: User) -> Record:
        return await start(data, user, key)

    @app.post("/diagnoses/{key}/questions")
    def ask(key: str, data: Ask, user: User) -> Record:
        return service.ask(key, data, user)

    def browser_record(
        key: str,
        bearer: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
        basic: Annotated[HTTPBasicCredentials | None, Depends(HTTPBasic(auto_error=False))],
    ) -> Record:
        if bearer:
            return get_record(key, authenticate(bearer))
        if basic and basic.username == "developer" and basic.password in identities:
            return get_record(key, identities[basic.password])
        raise HTTPException(401, "Report login required", headers={"WWW-Authenticate": "Basic"})

    install(app, browser_record)
    return app
