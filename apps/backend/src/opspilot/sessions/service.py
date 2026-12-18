import asyncio
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.pool import QueuePool

from opspilot.diagnosis.models import Replay, Report
from opspilot.runtime import CheckpointStore
from opspilot.storage import Conflict, DatabaseStore, add_question, ensure_report, history, reserve


class Forbidden(Exception):
    pass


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

    def authorize(self, user: Identity) -> None:
        if self.service != "orders" or self.service not in user.services:
            raise Forbidden("Service unavailable")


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
    def __init__(self, engine: Engine, diagnose: Diagnose):
        self.engine = engine
        self.diagnose = diagnose
        self.store = DatabaseStore(engine)
        self.active: set[str] = set()
        # Reserve capacity for independently committed checkpoints.
        self.slots = asyncio.Semaphore(
            max(1, engine.pool.size() // 2) if isinstance(engine.pool, QueuePool) else 1
        )

    def get_record(self, key: str, user: Identity) -> Record:
        row, questions = history(self.engine, key, user.subject, user.services)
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
        add_question(self.engine, key, user.subject, user.services, data.request_id, data.question)
        return self.get_record(key, user)

    async def start(self, data: Start, user: Identity, parent: str | None = None) -> Record:
        data.authorize(user)
        key = await asyncio.to_thread(
            reserve,
            self.engine,
            user.subject,
            data.service,
            parent,
            user.entry,
            data.request_id,
            data.event_id,
            data.pair.model_dump_json(),
        )
        if key in self.active:
            raise Conflict("Diagnosis in progress")
        self.active.add(key)
        try:
            async with self.slots:
                loop = asyncio.get_running_loop()

                def generate() -> str:
                    # SQL stays on the transaction thread, async tools on the caller's loop.
                    result = asyncio.run_coroutine_threadsafe(
                        self.diagnose(data.pair, diagnosis_id=key, store=self.store), loop
                    ).result()
                    if result.diagnosis_id != key:
                        raise ValueError("Report belongs to another diagnosis")
                    return result.model_dump_json()

                await asyncio.to_thread(ensure_report, self.engine, key, generate)
        finally:
            self.active.remove(key)
        return await asyncio.to_thread(self.get_record, key, user)
