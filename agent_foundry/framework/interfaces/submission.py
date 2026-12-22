from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Protocol

from agent_foundry.framework.audit import AuditReason
from agent_foundry.framework.authorization import CallContext, GrantKey, PrincipalKind

if TYPE_CHECKING:
    from .usage import UsageRecord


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
    active_run_id: str | None
    created_at: datetime
    purpose: Literal["debug"] = field(init=False, default="debug")
    initial_tools: frozenset[tuple[str, str]] = field(init=False, default=frozenset())
    experiment_id: None = field(init=False, default=None)
    release_seq: None = field(init=False, default=None)

    def allows_actor(self, actor: CallContext) -> bool:
        if actor.scope != self.scope:
            return False
        if actor.principal_kind == self.principal_kind and actor.principal_id == self.principal_id:
            return True
        return (
            self.principal_kind == actor.principal_kind == PrincipalKind.USER
            and "session.manage_all" in actor.permissions
        )

    @property
    def owner(self) -> GrantKey:
        return GrantKey(self.principal_kind, self.principal_id, self.scope, self.agent_id)


@dataclass(frozen=True, slots=True)
class SessionCursor:
    snapshot: int
    before: int

    def __post_init__(self) -> None:
        if (
            type(self.snapshot) is not int
            or type(self.before) is not int
            or not 0 < self.before <= self.snapshot
        ):
            raise ValueError("会话游标无效")


@dataclass(frozen=True, slots=True)
class SessionPage:
    sessions: tuple[Session, ...]
    next_cursor: SessionCursor | None


type RunStatus = Literal["PENDING", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "TIMEOUT"]


@dataclass(frozen=True, slots=True)
class Run:
    run_id: str
    session_id: str
    request_id: str
    queued_at: datetime
    engine: str
    model: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    error_code: AuditReason | None = None
    status: RunStatus = field(init=False, default="PENDING")

    @property
    def defers_session_release(self) -> bool:
        return self.started_at is not None and self.status in ("CANCELLED", "TIMEOUT")

    def __post_init__(self) -> None:
        if self.ended_at is not None:
            if self.error_code == AuditReason.CANCELLED:
                object.__setattr__(self, "status", "CANCELLED")
            elif self.error_code in (AuditReason.QUEUE_TIMEOUT, AuditReason.RUN_TIMEOUT):
                object.__setattr__(self, "status", "TIMEOUT")
            else:
                object.__setattr__(self, "status", "FAILED" if self.error_code else "COMPLETED")
        elif self.started_at is not None:
            object.__setattr__(self, "status", "RUNNING")


@dataclass(frozen=True, slots=True)
class RunView(Run):
    reply: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class RunEvent:
    run_id: str
    sequence: int
    occurred_at: datetime
    kind: RunStatus | Literal["DELTA"] = "PENDING"
    text: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.kind != "DELTA" and self.text is not None:
            raise ValueError("只有流式事件可附带片段")
        if (self.kind == "PENDING") != (self.sequence == 1):
            raise ValueError("首事件须为 PENDING")


@dataclass(frozen=True, slots=True)
class Message:
    message_id: str
    session_id: str
    run_id: str
    sequence: int
    body: str
    created_at: datetime
    role: Literal["user", "assistant"] = "user"

    def __post_init__(self) -> None:
        if self.sequence == 1 and self.role != "user":
            raise ValueError("首问须为用户消息")


@dataclass(frozen=True, slots=True)
class RecoveryMapping:
    session_id: str
    engine: str
    native_session_id: str = field(repr=False)
    history_ref: str = field(repr=False)


class SessionConflict(RuntimeError):
    """会话已被占用或恢复位置已变化。"""


class SessionStore(Protocol):
    def get_session(self, session_id: str) -> Session | None: ...

    def claim_session(self, mapping: RecoveryMapping, run_id: str) -> None:
        """按原映射快照占用空闲会话，提交时复核。"""
        ...

    def consume_mapping(self, session_id: str, run_id: str) -> None:
        """随执行启动撤下原映射，成功终态再保存确认过的位置。"""
        ...

    def get_recovery_mapping(self, session_id: str) -> RecoveryMapping | None: ...

    def release_session(
        self,
        session_id: str,
        run_id: str,
        *,
        reply: str | None,
        mapping: RecoveryMapping | None,
    ) -> None:
        """通常随终态释放。运行中取消或超时须等引擎和工作目录清理完再单独释放。"""
        ...

    def insert_session(self, session: Session) -> None: ...

    def recent_sessions(
        self, kind: PrincipalKind, principal_id: str, scope: str, cursor: SessionCursor | None
    ) -> Iterator[tuple[Session, SessionCursor]]:
        """固定首屏的活动顺序，按最近提交倒序返回会话和下一位置。"""
        ...

    def list_sessions(self) -> tuple[Session, ...]: ...

    def append_message(self, message: Message) -> None: ...

    def message_page(
        self, session_id: str, after_sequence: int, limit: int
    ) -> tuple[Message, ...]: ...

    def list_messages(self) -> tuple[Message, ...]: ...


class SubmissionDenied(PermissionError):
    pass


class CapacityExceeded(RuntimeError):
    pass


class ExecutorUnconfirmed(RuntimeError):
    """原执行者可能仍在运行，不能接管它占用的会话。"""


class RunStore(Protocol):
    def append_usage(self, record: "UsageRecord") -> None: ...

    def list_usage(self, run_id: str) -> tuple["UsageRecord", ...]: ...

    def recoverable_runs(self) -> tuple[Run, ...]:
        """在启动事务内查找执行者已失效的占用，归属不明时拒绝恢复。"""
        ...

    def check_capacity(self, capacity: int) -> None:
        """按排队和运行的总容量检查，提交时复核。"""
        ...

    def insert_run(self, run: Run, capacity: int, actor: CallContext) -> None: ...

    def start_run(self, run_id: str, at: datetime) -> None: ...

    def append_fragment(self, run_id: str, at: datetime, text: str | None) -> None: ...

    def get_run(self, run_id: str) -> Run | None: ...

    def event_page(self, run_id: str, after_sequence: int, limit: int) -> tuple[RunEvent, ...]: ...

    def get_event(self, run_id: str, sequence: int) -> RunEvent | None: ...

    def finish_run(
        self,
        run_id: str,
        at: datetime,
        *,
        error_code: AuditReason | None = None,
        model: str | None = None,
    ) -> None:
        """按原状态提交唯一终态和事件。排队时只可取消或排队超时。"""
        ...

    def append_event(self, event: RunEvent) -> None: ...

    def list_runs(self) -> tuple[Run, ...]: ...

    def list_events(self) -> tuple[RunEvent, ...]: ...
