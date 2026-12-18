import json
from asyncio import to_thread
from collections.abc import Callable
from uuid import uuid4

from sqlalchemy import Engine, ForeignKey, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from opspilot.runtime import State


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


class DatabaseStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    def _load(self, diagnosis_id: str) -> State | None:
        with Session(self.engine) as db:
            row = db.get(Checkpoint, diagnosis_id)
            return State.model_validate_json(row.state) if row else None

    async def load(self, diagnosis_id: str) -> State | None:
        return await to_thread(self._load, diagnosis_id)

    def _save(self, state: State) -> None:
        with Session(self.engine) as db, db.begin():
            db.merge(
                Checkpoint(diagnosis_id=state.task.diagnosis_id, state=state.model_dump_json())
            )

    async def save(self, state: State) -> None:
        await to_thread(self._save, state)


def reserve(
    engine: Engine,
    subject: str,
    service: str,
    parent_id: str | None,
    entry: str,
    request_id: str,
    event_id: str,
    pair: str,
) -> str:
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
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            original = db.scalar(
                select(Diagnosis).filter_by(subject=subject, request_id=request_id)
            )
            if original is None:
                raise
            authorized(db, original.id, subject, frozenset({service}))
            if (original.parent_id, original.event_id, json.loads(original.pair)) != (
                parent_id,
                event_id,
                json.loads(pair),
            ):
                raise Conflict("Request ID already used for different inputs") from None
            return original.id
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


def ensure_report(engine: Engine, key: str, generate: Callable[[], str]) -> None:
    # Hold the row lock until publication. Independent checkpoints survive a crash.
    with Session(engine) as db, db.begin():
        row = db.scalar(
            select(Diagnosis).where(Diagnosis.id == key).with_for_update(skip_locked=True)
        )
        if row is None:
            raise Conflict("Diagnosis in progress")
        if row.report is None:
            row.report = generate()
