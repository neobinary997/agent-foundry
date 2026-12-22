from contextlib import AbstractContextManager
from typing import Protocol

from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.agents import AgentStore
from agent_foundry.framework.interfaces.channels import ChannelStore
from agent_foundry.framework.interfaces.grants import GrantStore
from agent_foundry.framework.interfaces.resources import ResourceStore
from agent_foundry.framework.interfaces.submission import RunStore, SessionStore


class AuditStore(Protocol):
    def append(self, event: AuditEvent) -> None: ...


class Transaction(Protocol):
    @property
    def sessions(self) -> SessionStore: ...

    @property
    def runs(self) -> RunStore: ...

    @property
    def agents(self) -> AgentStore: ...

    @property
    def channels(self) -> ChannelStore: ...

    @property
    def grants(self) -> GrantStore: ...

    @property
    def audit(self) -> AuditStore: ...

    @property
    def resources(self) -> ResourceStore: ...


class Storage(Protocol):
    def close(self) -> None: ...

    @property
    def persistent_audit(self) -> bool: ...

    def transaction(self) -> AbstractContextManager[Transaction]: ...

    def query_audit(
        self, context: CallContext, *, request_id: str | None = None
    ) -> tuple[AuditEvent, ...]:
        """按调用者的审计权限与范围读取已提交记录，独立审计查询行为。"""
        ...
