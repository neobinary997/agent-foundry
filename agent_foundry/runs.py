"""Run records and ordered events. A Runtime cannot commit a terminal state."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from threading import Lock
from typing import Protocol
from uuid import uuid4

from .runtime import AgentError, Event, Result, ToolEvent, Usage
from .sessions import MemorySessionStore, SessionStore


class StorageError(AgentError):
    """An execution record could not be committed."""


class RunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"

    @property
    def terminal(self) -> bool:
        return self not in (RunStatus.PENDING, RunStatus.RUNNING)


@dataclass(frozen=True)
class RunEvent:
    run_id: str
    sequence: int
    kind: str
    text: str = ""
    tool: ToolEvent | None = None
    usage: Usage | None = None


@dataclass(frozen=True)
class AgentRun:
    id: str
    session_id: str
    status: RunStatus
    created_at: datetime
    input: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    output: str | None = None
    error: str | None = None
    usage: Usage | None = None
    tool_count: int | None = None
    events: tuple[RunEvent, ...] = ()


class RunStore(Protocol):
    sessions: SessionStore

    def create(self, session_id: str, message: str) -> AgentRun: ...
    def get(self, run_id: str) -> AgentRun: ...
    def start(self, run_id: str) -> None: ...
    def observe(self, run_id: str, event: Event) -> None: ...
    def finish(
        self,
        run_id: str,
        status: RunStatus,
        *,
        result: Result | None = None,
        error: str | None = None,
    ) -> bool: ...


_CREDENTIAL = re.compile(
    r"""(?ix)(\b(?:[\w-]*(?:token|password|secret|api[_-]?key)|authorization)["']?\s*[:=]\s*"""
    r"""(?:bearer\s+|basic\s+)?|\bbearer\s+)("[^"\n]*"|'[^'\n]*'|[^\s,;&}]*)"""
)


def redact_credentials(text: str) -> str:
    return _CREDENTIAL.sub(r"\1[redacted]", text)


class MemoryRunStore:
    def __init__(
        self,
        redact: Callable[[str], str] = redact_credentials,
        *,
        sessions: SessionStore | None = None,
    ) -> None:
        self.sessions: SessionStore = sessions if sessions is not None else MemorySessionStore()
        self._redact = redact
        self._lock = Lock()
        self._runs: dict[str, AgentRun] = {}
        self._events: dict[str, list[RunEvent]] = {}
        self._message_tail: dict[str, str | None] = {}

    def create(self, session_id: str, message: str) -> AgentRun:
        run_id = str(uuid4())
        run = AgentRun(
            run_id, session_id, RunStatus.PENDING, datetime.now(UTC), self._redact(message)
        )
        with self._lock:
            self._record(run, "pending")
        return self.get(run_id)

    def get(self, run_id: str) -> AgentRun:
        with self._lock:
            return replace(self._runs[run_id], events=tuple(self._events[run_id]))

    def _record(
        self,
        run: AgentRun,
        kind: str,
        text: str = "",
        tool: ToolEvent | None = None,
        usage: Usage | None = None,
        *,
        native_id: str | None = None,
    ) -> None:
        history = self._events.get(run.id, [])
        event = RunEvent(run.id, len(history) + 1, kind, text, tool, usage)
        self._write(run, event, native_id)
        self._runs[run.id] = run
        history.append(event)
        self._events[run.id] = history

    def _write(self, run: AgentRun, event: RunEvent, native_id: str | None) -> None:
        if run.status == RunStatus.COMPLETED and self.sessions.get(run.session_id) is not None:
            self.sessions.save_native_id(run.session_id, native_id)

    def start(self, run_id: str) -> None:
        with self._lock:
            run = self._runs[run_id]
            if run.status != RunStatus.PENDING:
                raise ValueError("只有排队中的执行可以启动")
            self._record(
                replace(run, status=RunStatus.RUNNING, started_at=datetime.now(UTC)), "started"
            )

    def observe(self, run_id: str, event: Event) -> None:
        with self._lock:
            if self._runs[run_id].status != RunStatus.RUNNING:
                return
            run = self._runs[run_id]
            if event.usage is not None:
                run = replace(run, usage=event.usage)
            if event.kind not in ("message", "tool_call", "tool_result", "usage"):
                if event.usage is not None and self._runs[run_id].usage != event.usage:
                    self._record(run, "usage", usage=event.usage)
                return
            tool = event.tool
            if tool:
                tool = replace(
                    tool,
                    call_id=self._redact(tool.call_id),
                    name=self._redact(tool.name) if tool.name else None,
                    server=self._redact(tool.server) if tool.server else None,
                )
            # Only messages carry free text. Tool payloads stay outside the history.
            text = ""
            if event.kind == "message":
                text = self._redact(event.text)
                # Fragments have no reliable value delimiter. Once a credential starts,
                # suppress further fragments and redact the final answer independently.
                tail = self._message_tail.get(run_id, "")
                if tail is None or _CREDENTIAL.search(tail + event.text):
                    text = "[redacted]"
                    self._message_tail[run_id] = None
                else:
                    self._message_tail[run_id] = (tail + text)[-64:]
            self._record(run, event.kind, text, tool, event.usage)

    def finish(
        self,
        run_id: str,
        status: RunStatus,
        *,
        result: Result | None = None,
        error: str | None = None,
    ) -> bool:
        with self._lock:
            run = self._runs[run_id]
            if not status.terminal:
                raise ValueError("必须指定执行终态")
            if run.status.terminal:
                return False
            if run.status == RunStatus.PENDING and status not in (
                RunStatus.CANCELLED,
                RunStatus.TIMEOUT,
            ):
                raise ValueError("排队中只能取消或超时")
            if (status == RunStatus.COMPLETED) != (result is not None) or (
                result is not None and error is not None
            ):
                raise ValueError("执行结果与终态不匹配")
            output = self._redact(result.text) if result else None
            error = self._redact(error) if error else None
            final = replace(
                run,
                status=status,
                ended_at=datetime.now(UTC),
                output=output,
                error=error,
                usage=result.usage if result and result.usage else run.usage,
                tool_count=result.tool_count if result else None,
            )
            self._record(
                final,
                status.lower(),
                output or error or "",
                native_id=result.native_session_id if result else None,
            )
            self._message_tail.pop(run_id, None)
            return True
