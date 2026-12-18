from collections.abc import Callable, Mapping
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBasic,
    HTTPBasicCredentials,
    HTTPBearer,
)
from sqlalchemy import Engine

from opspilot.diagnosis.models import Replay
from opspilot.diagnosis.replay import replay
from opspilot.report_api import install
from opspilot.storage import Conflict, Unavailable

from .service import Ask, Diagnose, Forbidden, Identity, Record, SessionService, Start


def create_app(
    engine: Engine,
    identities: Mapping[str, Identity],
    diagnose: Diagnose = replay,
    *,
    validate: Callable[[Replay], None] | None = None,
) -> FastAPI:
    app = FastAPI(title="OpsPilot")
    service = SessionService(engine, diagnose)

    async def handle_error(request: Request, error: Exception) -> JSONResponse:
        status = (
            403 if isinstance(error, Forbidden) else 404 if isinstance(error, Unavailable) else 409
        )
        return JSONResponse({"detail": str(error)}, status_code=status)

    for problem in (Conflict, Unavailable, Forbidden):
        app.add_exception_handler(problem, handle_error)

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
        data.authorize(user)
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
