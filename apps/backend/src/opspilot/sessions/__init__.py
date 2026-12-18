from asyncio import Semaphore
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBasic,
    HTTPBasicCredentials,
    HTTPBearer,
)
from pydantic import BaseModel, Field
from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool
from starlette.concurrency import run_in_threadpool

from opspilot.diagnosis.models import Replay, Report
from opspilot.diagnosis.replay import replay
from opspilot.notifications import install
from opspilot.runtime import CheckpointStore

from .storage import Base, DatabaseStore, Diagnosis, Question, authorized, reserve

metadata = Base.metadata


@dataclass(frozen=True)
class Identity:
    subject: str
    entry: str
    services: frozenset[str]


class Diagnose(Protocol):
    async def __call__(
        self, pair: Replay, *, diagnosis_id: str, store: CheckpointStore
    ) -> Report: ...


class Start(BaseModel):
    service: str
    request_id: str = Field(min_length=1, max_length=128)
    event_id: str = Field(min_length=1, max_length=128)
    pair: Replay


class Ask(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=2000)


class Record(BaseModel):
    diagnosis_id: str
    session_id: str
    parent_id: str | None
    event_id: str
    entry: str
    pair: Replay
    report: Report | None
    questions: list[str]


def create_app(
    engine: Engine,
    identities: Mapping[str, Identity],
    diagnose: Diagnose = replay,
    *,
    validate: Callable[[Replay], None] | None = None,
) -> FastAPI:
    app = FastAPI(title="OpsPilot")
    store = DatabaseStore(engine)
    active: set[str] = set()
    # A running diagnosis needs a second connection for durable checkpoints.
    slots = Semaphore(max(1, engine.pool.size() // 2) if isinstance(engine.pool, QueuePool) else 1)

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
        with Session(engine) as db:
            row = authorized(db, key, user.subject, user.services)
            questions = db.scalars(
                select(Question.text).where(Question.diagnosis_id == key).order_by(Question.id)
            )
            return Record(
                diagnosis_id=key,
                session_id=row.session_id,
                parent_id=row.parent_id,
                event_id=row.event_id,
                entry=row.entry,
                pair=Replay.model_validate_json(row.pair),
                report=Report.model_validate_json(row.report) if row.report else None,
                questions=list(questions),
            )

    async def start(data: Start, user: Identity, parent: str | None = None) -> Record:
        if data.service != "orders" or data.service not in user.services:
            raise HTTPException(403, "Service unavailable")
        if validate:
            validate(data.pair)
        key = await run_in_threadpool(
            reserve,
            engine,
            user.subject,
            data.service,
            parent,
            user.entry,
            data.request_id,
            data.event_id,
            data.pair.model_dump_json(),
        )
        if key in active:
            raise HTTPException(409, "Diagnosis in progress")
        active.add(key)
        try:
            # The report transaction guards execution across PostgreSQL processes.
            # Checkpoints commit independently so a crashed runner can resume.
            async with slots:
                with Session(engine) as db:
                    stmt = (
                        select(Diagnosis)
                        .where(Diagnosis.id == key)
                        .with_for_update(skip_locked=True)
                    )
                    row = await run_in_threadpool(db.scalar, stmt)
                    if row is None:
                        raise HTTPException(409, "Diagnosis in progress")
                    if row.report is None:
                        report = await diagnose(data.pair, diagnosis_id=key, store=store)
                        if report.diagnosis_id != key:
                            raise ValueError("Report belongs to another diagnosis")
                        row.report = report.model_dump_json()
                        await run_in_threadpool(db.commit)
        finally:
            active.remove(key)
        return await run_in_threadpool(get_record, key, user)

    @app.post("/diagnoses")
    async def create(data: Start, user: User) -> Record:
        return await start(data, user)

    @app.post("/diagnoses/{key}/retry")
    async def rediagnose(key: str, data: Start, user: User) -> Record:
        return await start(data, user, key)

    @app.post("/diagnoses/{key}/questions")
    def ask(key: str, data: Ask, user: User) -> Record:
        with Session(engine) as db:
            if not authorized(db, key, user.subject, user.services).report:
                raise HTTPException(409, "Diagnosis incomplete")
            db.add(Question(diagnosis_id=key, request_id=data.request_id, text=data.question))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                question = db.scalar(
                    select(Question).filter_by(diagnosis_id=key, request_id=data.request_id)
                )
                if not question:
                    raise
                if question.text != data.question:
                    raise HTTPException(409, "Conflicting question") from None
        return get_record(key, user)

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
