from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.agents import Agent, Draft
from agent_foundry.framework.interfaces.storage import Storage


class AgentCreationDenied(PermissionError):
    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        super().__init__("缺少 agent.create 权限")


class AgentService:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def create_agent(self, name: str, context: CallContext) -> Draft:
        if AuditAction.AGENT_CREATE not in context.permissions:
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

        if not isinstance(name, str) or not name.strip():
            self._record_failure(context, "agents", AuditReason.INVALID_CONFIG)
            raise ValueError("Agent 名称不能为空")

        agent = Agent(agent_id=uuid4().hex, name=name)
        draft = Draft(agent_id=agent.agent_id, version=1)
        try:
            with self._storage.transaction() as tx:
                tx.agents.insert_agent(agent)
                tx.agents.append_draft(draft)
                tx.audit.append(
                    AuditEvent(
                        context,
                        AuditAction.AGENT_CREATE,
                        agent.agent_id,
                        result=AuditResult.SUCCESS,
                    )
                )
        except Exception:
            self._record_failure(context, agent.agent_id, AuditReason.STORAGE_FAILURE)
            raise
        return draft

    def _record_failure(self, context: CallContext, target_id: str, reason: AuditReason) -> None:
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                AuditAction.AGENT_CREATE,
                target_id,
                result=AuditResult.FAILURE,
                reason_code=reason,
            ),
        )
