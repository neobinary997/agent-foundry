from uuid import uuid4

from sqlalchemy import Engine, ForeignKey, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from opspilot.evidence.models import Replay
from opspilot.infrastructure import run_sync
from opspilot.queue import DiagnosisQueue, Entry, Job
from opspilot.runtime import IncompatibleCheckpoint, Limits, State, restore_checkpoint
from opspilot.runtime.state import DEFAULT_LIMITS


class Conflict(Exception):
    pass


class Unavailable(Exception):
    pass


class Base(DeclarativeBase):
    pass


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(primary_key=True)
    subject: Mapped[str]
    service: Mapped[str]


class Diagnosis(Base):
    __tablename__ = "diagnoses"
    __table_args__ = (UniqueConstraint("subject", "request_id"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("diagnoses.id"))
    subject: Mapped[str]
    request_id: Mapped[str]
    entry: Mapped[str]
    event_id: Mapped[str]
    pair: Mapped[str]
    report: Mapped[str | None]


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (UniqueConstraint("diagnosis_id", "request_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    diagnosis_id: Mapped[str] = mapped_column(ForeignKey("diagnoses.id"))
    request_id: Mapped[str]
    text: Mapped[str]


class Checkpoint(Base):
    __tablename__ = "diagnosis_checkpoints"

    diagnosis_id: Mapped[str] = mapped_column(primary_key=True)
    state: Mapped[str]


class BudgetSnapshot(Base):
    __tablename__ = "diagnosis_budgets"
    diagnosis_id: Mapped[str] = mapped_column(primary_key=True)
    limits: Mapped[str]


class DatabaseStore:
    def __init__(self, engine: Engine, limits: Limits = DEFAULT_LIMITS):
        self.engine = engine
        self.limits = limits

    def _load(self, diagnosis_id: str) -> State | None:
        with Session(self.engine) as db:
            row = db.get(Checkpoint, diagnosis_id)
            try:
                return restore_checkpoint(row.state if row else None, diagnosis_id)
            except IncompatibleCheckpoint as exc:
                raise Conflict("Incompatible checkpoint. Manual review required") from exc

    async def load(self, diagnosis_id: str) -> State | None:
        return await run_sync(self._load, diagnosis_id)

    def _save(self, state: State) -> None:
        with Session(self.engine) as db, db.begin():
            db.merge(
                Checkpoint(diagnosis_id=state.task.diagnosis_id, state=state.model_dump_json())
            )

    async def save(self, state: State) -> None:
        # A disconnected client can retry the request with its existing reservations.
        if state.stop_reason != "cancelled":
            await run_sync(self._save, state)


def reserve(
    engine: Engine,
    subject: str,
    service: str,
    parent_id: str | None,
    entry: str,
    request_id: str,
    event_id: str,
    pair: str,
    limits: Limits = DEFAULT_LIMITS,
    *,
    queue: DiagnosisQueue | None = None,
) -> str:
    queue = queue or DiagnosisQueue(engine)
    with Session(engine) as db:
        if parent_id:
            parent = authorized(db, parent_id, subject, frozenset({service}))
            if not parent.report:
                raise Conflict("Original diagnosis incomplete")
            session_id = parent.session_id
        else:
            session_id = uuid4().hex
            db.add(Conversation(id=session_id, subject=subject, service=service))
            db.flush()

        key = uuid4().hex
        db.add(BudgetSnapshot(diagnosis_id=key, limits=limits.model_dump_json()))
        db.add(
            Diagnosis(
                id=key,
                subject=subject,
                request_id=request_id,
                session_id=session_id,
                parent_id=parent_id,
                entry=entry,
                event_id=event_id,
                pair=pair,
            )
        )
        checkpoint = None
        admission_limits: Limits | None = limits
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            original = db.scalar(
                select(Diagnosis).filter_by(subject=subject, request_id=request_id)
            )
            if original is None:
                raise
            authorized(db, original.id, subject, frozenset({service}))
            if (
                original.parent_id,
                original.event_id,
                Replay.model_validate_json(original.pair),
            ) != (
                parent_id,
                event_id,
                Replay.model_validate_json(pair),
            ):
                raise Conflict("Request ID already used for different inputs") from None
            if original.report:
                return original.id
            key = original.id
            checkpoint = db.get(Checkpoint, key)
            snapshot = db.get(BudgetSnapshot, key)
            if snapshot:
                admission_limits = Limits.model_validate_json(snapshot.limits)
            else:
                admission_limits = None if checkpoint else DEFAULT_LIMITS
        queue.enqueue(
            key,
            [event_id],
            manual=True,
            limits=admission_limits,
            session=db,
            checkpoint=checkpoint.state if checkpoint else None,
        )
        db.commit()
        return key


def authorized(db: Session, key: str, subject: str, services: frozenset[str]) -> Diagnosis:
    row = db.scalar(
        select(Diagnosis)
        .join(Conversation)
        .where(
            Diagnosis.id == key, Conversation.subject == subject, Conversation.service.in_(services)
        )
    )
    if not row:
        raise Unavailable("Diagnosis unavailable")
    return row


def report_data(db: Session, key: str) -> tuple[str, str]:
    row = db.get(Diagnosis, key)
    if row is None or not row.report:
        raise ValueError("report not available")
    return row.report, row.pair


def history(
    engine: Engine, key: str, subject: str, services: frozenset[str]
) -> tuple[Diagnosis, list[str]]:
    with Session(engine) as db:
        row = authorized(db, key, subject, services)
        questions = db.scalars(
            select(Question.text).where(Question.diagnosis_id == key).order_by(Question.id)
        )
        return row, list(questions)


def add_question(
    engine: Engine, key: str, subject: str, services: frozenset[str], request_id: str, text: str
) -> None:
    with Session(engine) as db:
        if not authorized(db, key, subject, services).report:
            raise Conflict("Diagnosis incomplete")
        db.add(Question(diagnosis_id=key, request_id=request_id, text=text))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            question = db.scalar(
                select(Question).filter_by(diagnosis_id=key, request_id=request_id)
            )
            if not question:
                raise
            if question.text != text:
                raise Conflict("Conflicting question") from None


def manual_pair(engine: Engine, key: str) -> Replay:
    with Session(engine) as db:
        return Replay.model_validate_json(db.get_one(Diagnosis, key).pair)


def unpublished(engine: Engine) -> list[Job]:
    with Session(engine) as db:
        rows = db.scalars(
            select(Entry.payload)
            .join(Diagnosis, Diagnosis.id == Entry.diagnosis_id)
            .where(
                Diagnosis.report.is_(None),
                Entry.status.in_(("completed", "handoff")),
                Entry.payload["manual"].as_boolean().is_(True),
            )
        )
        return [Job.model_validate(row) for row in rows]


def publish(engine: Engine, key: str, report: str) -> None:
    with Session(engine) as db, db.begin():
        db.execute(
            update(Diagnosis)
            .where(Diagnosis.id == key, Diagnosis.report.is_(None))
            .values(report=report)
        )
