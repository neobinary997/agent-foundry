import asyncio
from dataclasses import dataclass
from functools import partial
from time import monotonic
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import Engine

from opspilot.config.catalog import DEFAULT_CATALOG, Catalog, Target
from opspilot.evidence.models import Question, Replay, Report
from opspilot.infrastructure import log_event, run_sync
from opspilot.queue import DiagnosisQueue, Job, LeaseLost
from opspilot.queue.worker import Diagnose as Diagnose
from opspilot.queue.worker import recover_report, run_manual
from opspilot.runtime import Limits
from opspilot.runtime.state import DEFAULT_LIMITS
from opspilot.storage import (
    Conflict,
    add_question,
    history,
    manual_pair,
    publish,
    reserve,
    unpublished,
)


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


class Start(BaseModel):
    question: Question | None = None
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
        queue: DiagnosisQueue | None = None,
    ):
        self.catalog = catalog
        self.engine = engine
        self.diagnose = diagnose
        self.limits = limits
        self.queue = queue or DiagnosisQueue(engine)
        self.worker = uuid4().hex
        self.waiting: set[str] = set()
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.lock = asyncio.Lock()
        self.serving = False

    async def _publish(self, job: Job) -> None:
        pair = await run_sync(manual_pair, self.engine, job.diagnosis_id)
        report = await recover_report(job, pair, self.catalog)
        await run_sync(publish, self.engine, job.diagnosis_id, report.model_dump_json())

    async def _work(self, job: Job) -> None:
        pair = await run_sync(manual_pair, self.engine, job.diagnosis_id)
        try:
            done = await run_manual(self.queue, job, pair, self.diagnose)
        except LeaseLost:
            log_event(job.diagnosis_id, "worker", error="lease_lost")
            return
        await self._publish(done)

    def _completed(self, key: str, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and task.exception():
            log_event(key, "worker", error="internal")
        if self.tasks.get(key) is task:
            del self.tasks[key]

    async def tick(self) -> None:
        async with self.lock:
            for item in await run_sync(unpublished, self.engine):
                if item.diagnosis_id not in self.tasks:
                    await self._publish(item)

            while len(self.tasks) < self.queue.settings.concurrency:
                job = await run_sync(self.queue.claim, self.worker, manual=True)
                if not job:
                    break
                key = job.diagnosis_id
                task = asyncio.create_task(self._work(job))
                self.tasks[key] = task
                task.add_done_callback(partial(self._completed, key))

    async def serve(self) -> None:
        self.serving = True
        try:
            while True:
                await self.tick()
                await asyncio.sleep(0.25)
        finally:
            self.serving = False
            tasks = list(self.tasks.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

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
        pair = data.pair.model_copy(
            update={"target": target, "question": data.question or data.pair.question}
        )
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
            queue=self.queue,
        )
        if key in self.waiting:
            raise Conflict("Diagnosis in progress")
        self.waiting.add(key)
        started = monotonic()
        try:
            while True:
                record = await run_sync(self.get_record, key, user)
                if record.report:
                    log_event(key, "session", service=target.service, since=started)
                    return record
                if not self.serving:
                    await self.tick()
                if task := self.tasks.get(key):
                    await asyncio.shield(task)
                else:
                    await asyncio.sleep(0.1)
        finally:
            self.waiting.remove(key)
