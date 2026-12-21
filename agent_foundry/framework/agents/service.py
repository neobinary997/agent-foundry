from typing import Never

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    record_audit,
)
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.storage import Storage


class AgentCreationDenied(PermissionError):
    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        super().__init__("缺少 agent.create 权限")


class AgentService:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def create_agent(self, name: str, context: CallContext) -> Never:
        if AuditAction.AGENT_CREATE in context.permissions:
            raise NotImplementedError("Agent 创建尚未实现")

        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                action=AuditAction.AGENT_CREATE,
                target_id="agents",
                decision=AuditDecision.DENY,
                reason_code=AuditReason.PERMISSION_DENIED,
            ),
        )
        raise AgentCreationDenied(context.request_id)
