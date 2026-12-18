import asyncio
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.pool import QueuePool

from opspilot.catalog import DEFAULT_CATALOG, Catalog, Target
from opspilot.diagnosis.models import Replay, Report
from opspilot.operations import log_event, run_sync
from opspilot.runtime import Limits
from opspilot.runtime.state import DEFAULT_LIMITS
from opspilot.storage import Conflict, DatabaseStore, add_question, ensure_report, history, reserve


class Forbidden(Exception):
    pass


@dataclass(frozen=True)
class Identity:
    subject: str
    entry: str
    services: frozenset[str]
    targets: frozenset[Target] | None = None

    def allowed(self, catalog: Catalog) -> frozenset[str]:
        return frozenset(
            s.target.key
            for s in catalog.entries
            if s.target.service in self.services
            and (self.targets is None or s.target in self.targets)
        )


class Diagnose(Protocol):
    async def __call__(
        self, pair: Replay, *, diagnosis_id: str, store: DatabaseStore
    ) -> Report: ...


class Start(BaseModel):
    environment: str | None = None
    instance: str | None = None
    service: str
    request_id: str = Field(min_length=1, max_length=128)
    event_id: str = Field(min_length=1, max_length=128)
    pair: Replay

    def authorize(self, user: Identity, catalog: Catalog = DEFAULT_CATALOG) -> Target:
        nested = self.pair.target if "target" in self.pair.model_fields_set else None
        try:
            target = catalog.resolve(
                self.service,
                self.environment
                if self.environment is not None
                else nested.environment
                if nested
                else None,
                self.instance if self.instance is not None else nested.instance if nested else None,
            ).target
        except ValueError:
            raise Forbidden("Service unavailable") from None
        if target.key not in user.allowed(catalog) or (nested and target != nested):
            raise Forbidden("Service unavailable")
        return target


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


class SessionService:
    def __init__(
        self,
        engine: Engine,
        diagnose: Diagnose,
        limits: Limits = DEFAULT_LIMITS,
        catalog: Catalog = DEFAULT_CATALOG,
    ):
        self.catalog = catalog
        self.engine = engine
        self.diagnose = diagnose
        self.limits = limits
        self.active: set[str] = set()
        # Reserve capacity for independently committed checkpoints.
        self.slots = asyncio.Semaphore(
            max(1, engine.pool.size() // 2) if isinstance(engine.pool, QueuePool) else 1
        )

    def get_record(self, key: str, user: Identity) -> Record:
        row, questions = history(self.engine, key, user.subject, user.allowed(self.catalog))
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

    def ask(self, key: str, data: Ask, user: Identity) -> Record:
        add_question(
            self.engine,
            key,
            user.subject,
            user.allowed(self.catalog),
            data.request_id,
            data.question,
        )
        return self.get_record(key, user)

    async def start(self, data: Start, user: Identity, parent: str | None = None) -> Record:
        target = data.authorize(user, self.catalog)
        pair = data.pair.model_copy(update={"target": target})
        key = await run_sync(
            reserve,
            self.engine,
            user.subject,
            target.key,
            parent,
            user.entry,
            data.request_id,
            data.event_id,
            pair.model_dump_json(),
            self.limits,
        )
        if key in self.active:
            raise Conflict("Diagnosis in progress")
        self.active.add(key)
        started = monotonic()
        try:
            async with self.slots:

                async def generate(limits: Limits) -> str:
                    result = await self.diagnose(
                        pair, diagnosis_id=key, store=DatabaseStore(self.engine, limits)
                    )
                    if result.diagnosis_id != key:
                        raise ValueError("Report belongs to another diagnosis")
                    return result.model_dump_json()

                await ensure_report(self.engine, key, generate)
        finally:
            self.active.remove(key)
        log_event(key, "session", service=target.service, since=started)
        return await run_sync(self.get_record, key, user)
