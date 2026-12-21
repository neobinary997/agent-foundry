from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from agent_foundry.framework.authorization import PrincipalKind


@dataclass(frozen=True, slots=True)
class Session:
    session_id: str
    principal_kind: PrincipalKind
    principal_id: str
    scope: str
    agent_id: str
    version: int
    application_revision: str
    configuration_fingerprint: str
    active_run_id: str
    created_at: datetime
    purpose: Literal["debug"] = field(init=False, default="debug")
    initial_tools: frozenset[tuple[str, str]] = field(init=False, default=frozenset())
    experiment_id: None = field(init=False, default=None)
    release_seq: None = field(init=False, default=None)


@dataclass(frozen=True, slots=True)
class Run:
    run_id: str
    session_id: str
    request_id: str
    queued_at: datetime
    status: Literal["PENDING"] = field(init=False, default="PENDING")


@dataclass(frozen=True, slots=True)
class RunEvent:
    run_id: str
    sequence: int
    occurred_at: datetime
    kind: Literal["PENDING"] = field(init=False, default="PENDING")


@dataclass(frozen=True, slots=True)
class Message:
    message_id: str
    session_id: str
    run_id: str
    sequence: int
    body: str
    created_at: datetime
    role: Literal["user"] = field(init=False, default="user")


class SessionStore(Protocol):
    def insert_session(self, session: Session) -> None: ...

    def list_sessions(self) -> tuple[Session, ...]: ...

    def append_message(self, message: Message) -> None: ...

    def list_messages(self) -> tuple[Message, ...]: ...


class SubmissionDenied(PermissionError):
    pass


class CapacityExceeded(RuntimeError):
    pass


class RunStore(Protocol):
    def check_capacity(self, capacity: int) -> None: ...

    def insert_run(self, run: Run, capacity: int) -> None: ...

    def append_event(self, event: RunEvent) -> None: ...

    def list_runs(self) -> tuple[Run, ...]: ...

    def list_events(self) -> tuple[RunEvent, ...]: ...
