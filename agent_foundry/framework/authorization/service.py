from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from agent_foundry.framework.interfaces.grants import GrantStore
from agent_foundry.framework.interfaces.storage import Storage

from .context import CallContext, PrincipalKind
from .grants import (
    AgentAction,
    AgentGrant,
    GrantKey,
    InvalidGrant,
    utc_instant,
    valid_identifier,
    validate_actions,
)


def has_agent_action(
    grants: GrantStore, context: CallContext, agent_id: str, action: AgentAction
) -> bool:
    key = GrantKey(context.principal_kind, context.principal_id, context.scope, agent_id)
    if action.covers_all_agents(context):
        return True
    grant = grants.get_grant(key)
    return grant is not None and action in grant.actions


class GrantService:
    def __init__(
        self, storage: Storage, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._storage = storage
        self._clock = clock

    def current_grant(self, context: CallContext, agent_id: str) -> AgentGrant | None:
        key = GrantKey(context.principal_kind, context.principal_id, context.scope, agent_id)
        with self._storage.transaction() as tx:
            return tx.grants.get_grant(key, at=self._clock())

    def grant(
        self,
        context: CallContext,
        agent_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        actions: frozenset[AgentAction],
        *,
        expires_at: datetime | None = None,
    ) -> AgentGrant:
        def add_actions(key: GrantKey, previous: AgentGrant | None) -> AgentGrant:
            validate_actions(actions)
            now = utc_instant(self._clock())
            deadline = utc_instant(expires_at) if expires_at is not None else None
            if deadline is not None and deadline <= now:
                raise InvalidGrant("授权截止时间须晚于当前时间")
            if previous is None or not previous.active_at(now):
                grant_id = previous.grant_id if previous is not None else uuid4().hex
                return AgentGrant(grant_id, key, actions, deadline)
            # 一个主体在同一范围内的所有动作共用有效期，增授不能顺带延长旧权限。
            if deadline is not None and deadline != previous.expires_at:
                raise InvalidGrant("增授权不能变更现有授权有效期")
            return replace(previous, actions=previous.actions | actions)

        return self._change_grant(
            context, agent_id, principal_kind, principal_id, AuditAction.AGENT_GRANT, add_actions
        )

    def revoke(
        self, context: CallContext, agent_id: str, principal_kind: PrincipalKind, principal_id: str
    ) -> None:
        def mark_revoked(_: GrantKey, previous: AgentGrant | None) -> AgentGrant:
            if previous is None:
                raise LookupError("授权不存在")
            return replace(previous, revoked=True)

        self._change_grant(
            context, agent_id, principal_kind, principal_id, AuditAction.AGENT_REVOKE, mark_revoked
        )

    def _change_grant(
        self,
        context: CallContext,
        agent_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        action: AuditAction,
        change: Callable[[GrantKey, AgentGrant | None], AgentGrant],
    ) -> AgentGrant:
        target = agent_id if valid_identifier(agent_id) else "agent_permissions"
        allowed = "grant.manage" in context.permissions
        decision = AuditEvent(
            context,
            action,
            target,
            decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
            reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
        )
        try:
            record_audit(self._storage.transaction, decision)
            if allowed:
                key = GrantKey(principal_kind, principal_id, context.scope, agent_id)
                with self._storage.transaction() as tx:
                    grant = change(key, tx.grants.get_grant_record(key))
                    tx.grants.save_grant(grant)
                    tx.audit.append(
                        AuditEvent(context, action, target, result=AuditResult.SUCCESS, grant=grant)
                    )
                return grant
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
                    action,
                    target,
                    result=AuditResult.FAILURE,
                    reason_code=reason,
                ),
            )
            raise
        raise PermissionError("缺少 grant.manage 权限")
