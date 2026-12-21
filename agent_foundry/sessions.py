"""Platform session metadata and private Runtime mappings."""

import hashlib
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import astuple, dataclass
from types import MappingProxyType
from typing import Protocol

from .authorization import CallContext, Tools
from .definitions import AgentDefinition
from .runtime import Runtime


@dataclass(frozen=True)
class Session:
    id: str
    owner: CallContext
    agent_id: str
    version: str
    runtime: str
    fingerprint: str
    tools: Tools
    persist: bool

    @classmethod
    def bind(
        cls, session_id: str, owner: CallContext, definition: AgentDefinition, runtime: Runtime
    ) -> "Session":
        # Keep a stable digest instead of storing instructions or server launch arguments.
        identity = (
            definition.instructions,
            definition.provider,
            definition.skills,
            sorted((server, sorted(names)) for server, names in definition.tools.items()),
            definition.timeout,
            type(runtime).__module__,
            type(runtime).__qualname__,
            runtime.provider,
            runtime.skills,
            tuple(astuple(server) for server in runtime.servers),
        )
        tools = {server.name: frozenset(server.tools) for server in runtime.servers}
        return cls(
            session_id,
            owner,
            definition.id,
            definition.version,
            definition.runtime,
            hashlib.sha256(repr(identity).encode()).hexdigest(),
            MappingProxyType(tools),
            definition.persist,
        )


class SessionStore(Protocol):
    def reserve(self, session: Session, *, new: bool) -> AbstractContextManager[None]: ...
    def release(self, session_id: str) -> None: ...
    def get(self, session_id: str) -> Session | None: ...
    def native_id(self, session_id: str) -> str | None: ...
    def save_native_id(self, session_id: str, native_id: str | None) -> None: ...


class SessionIndex:
    """Reservations span all frameworks sharing this index on one event loop."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._busy: set[str] = set()

    @contextmanager
    def reserve(self, session: Session, *, new: bool) -> Iterator[None]:
        if session.id in self._busy:
            raise RuntimeError("该会话已有待处理或运行中的执行")
        if new and session.id in self._sessions:
            raise ValueError("会话 ID 重复")
        if new:
            self._sessions[session.id] = session
        self._busy.add(session.id)
        try:
            yield
        except BaseException:
            self.release(session.id)
            if new:
                del self._sessions[session.id]
            raise

    def release(self, session_id: str) -> None:
        self._busy.remove(session_id)

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)


class MemorySessionStore(SessionIndex):
    def __init__(self) -> None:
        super().__init__()
        self._native: dict[str, str | None] = {}

    def native_id(self, session_id: str) -> str | None:
        return self._native.get(session_id)

    def save_native_id(self, session_id: str, native_id: str | None) -> None:
        if self._sessions[session_id].persist:
            self._native[session_id] = native_id
