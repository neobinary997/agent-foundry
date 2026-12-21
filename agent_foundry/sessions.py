"""Platform session metadata and private Runtime mappings."""

import hashlib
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
    def create(self, session: Session) -> None: ...
    def get(self, session_id: str) -> Session | None: ...
    def native_id(self, session_id: str) -> str | None: ...
    def save_native_id(self, session_id: str, native_id: str | None) -> None: ...


class MemorySessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._native: dict[str, str | None] = {}

    def create(self, session: Session) -> None:
        if session.id in self._sessions:
            raise ValueError("会话 ID 重复")
        self._sessions[session.id] = session

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def native_id(self, session_id: str) -> str | None:
        return self._native.get(session_id)

    def save_native_id(self, session_id: str, native_id: str | None) -> None:
        if self._sessions[session_id].persist:
            self._native[session_id] = native_id
