from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from agent_foundry.framework.interfaces.storage import Storage

from .context import CallContext, PrincipalKind
from .grants import (
    AgentAction,
    AgentGrant,
    GrantKey,
    InvalidGrant,
    valid_identifier,
    validate_actions,
)


class GrantService:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def current_grant(self, context: CallContext, agent_id: str) -> AgentGrant | None:
        key = GrantKey(context.principal_kind, context.principal_id, context.scope, agent_id)
        with self._storage.transaction() as tx:
            return tx.grants.get_grant(key)

    def grant(
        self,
        context: CallContext,
        agent_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        actions: frozenset[AgentAction],
    ) -> AgentGrant:
        target = agent_id if valid_identifier(agent_id) else "agent_permissions"
        allowed = "grant.manage" in context.permissions
        decision = AuditEvent(
            context,
            AuditAction.AGENT_GRANT,
            target,
            decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
            reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
        )
        try:
            record_audit(self._storage.transaction, decision)
            if allowed:
                key = GrantKey(principal_kind, principal_id, context.scope, agent_id)
                return self._add_actions(context, key, actions)
        except Exception as error:
            match error:
                case InvalidGrant():
                    reason = AuditReason.INVALID_CONFIG
                case LookupError():
                    reason = AuditReason.NOT_FOUND
                case _:
                    reason = AuditReason.STORAGE_FAILURE
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.AGENT_GRANT,
                    target,
                    result=AuditResult.FAILURE,
                    reason_code=reason,
                ),
            )
            raise
        raise PermissionError("缺少 grant.manage 权限")

    def _add_actions(
        self, context: CallContext, key: GrantKey, actions: frozenset[AgentAction]
    ) -> AgentGrant:
        validate_actions(actions)
        with self._storage.transaction() as tx:
            previous = tx.grants.get_grant(key)
            if previous is None:
                grant = AgentGrant(uuid4().hex, key, actions)
            else:
                grant = AgentGrant(previous.grant_id, key, previous.actions | actions)
            tx.grants.save_grant(grant)
            tx.audit.append(
                AuditEvent(
                    context,
                    AuditAction.AGENT_GRANT,
                    key.agent_id,
                    result=AuditResult.SUCCESS,
                    grant=grant,
                )
            )
            return grant
