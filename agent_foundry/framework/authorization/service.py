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
from agent_foundry.framework.interfaces.storage import Storage, Transaction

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


def has_history_access(tx: Transaction, context: CallContext) -> bool:
    action = AgentAction.READ_OWN_HISTORY
    return action.covers_all_agents(context) or any(
        has_agent_action(tx.grants, context, agent.agent_id, action)
        for agent in tx.agents.list_agents()
    )


_DEBUG_ACTIONS = frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY})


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

    def can_read_own_history(self, context: CallContext) -> bool:
        """只决定导航可见性，具体会话仍按当前授权和归属读取。"""
        with self._storage.transaction() as tx:
            return has_history_access(tx, context)

    def review_actions(
        self, context: CallContext, agent_id: str, employee: CallContext
    ) -> frozenset[AgentAction]:
        """管理者核对可信员工的当前有效动作，岗位权限与单独授权共同生效。"""
        return self.review_employee(context, agent_id, employee)[0]

    def review_employee(
        self, context: CallContext, agent_id: str, employee: CallContext
    ) -> tuple[frozenset[AgentAction], bool]:
        allowed = (
            "grant.manage" in context.permissions
            and employee.scope == context.scope
            and employee.principal_kind == PrincipalKind.USER
        )
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                AuditAction.AGENT_GRANT_READ,
                agent_id if valid_identifier(agent_id) else "agent_permissions",
                decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
            ),
        )
        if not allowed:
            raise PermissionError("无权核对该员工的授权")
        with self._storage.transaction() as tx:
            if tx.agents.get_agent(agent_id) is None:
                raise LookupError("Agent 不存在")
            key = GrantKey(employee.principal_kind, employee.principal_id, context.scope, agent_id)
            grant = tx.grants.get_grant(key, at=self._clock())
        effective = frozenset(
            action
            for action in AgentAction
            if action.covers_all_agents(employee) or (grant is not None and action in grant.actions)
        )

        return effective, grant is not None and grant.actions >= _DEBUG_ACTIONS

    def change_debug(
        self, context: CallContext, agent_id: str, employee: CallContext, *, enabled: bool
    ) -> None:
        if employee.principal_kind != PrincipalKind.USER or employee.scope != context.scope:
            raise PermissionError("员工不属于当前范围")
        if enabled:
            self.grant(
                context,
                agent_id,
                employee.principal_kind,
                employee.principal_id,
                _DEBUG_ACTIONS,
                debug_only=True,
            )
        else:
            self.revoke(
                context, agent_id, employee.principal_kind, employee.principal_id, debug_only=True
            )

    def grant(
        self,
        context: CallContext,
        agent_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        actions: frozenset[AgentAction],
        *,
        expires_at: datetime | None = None,
        debug_only: bool = False,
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
            context,
            agent_id,
            principal_kind,
            principal_id,
            AuditAction.AGENT_GRANT,
            add_actions,
            debug_only=debug_only,
        )

    def revoke(
        self,
        context: CallContext,
        agent_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        *,
        debug_only: bool = False,
    ) -> None:
        def mark_revoked(_: GrantKey, previous: AgentGrant | None) -> AgentGrant:
            if previous is None:
                raise LookupError("授权不存在")
            return replace(previous, revoked=True)

        self._change_grant(
            context,
            agent_id,
            principal_kind,
            principal_id,
            AuditAction.AGENT_REVOKE,
            mark_revoked,
            debug_only=debug_only,
        )

    def _change_grant(
        self,
        context: CallContext,
        agent_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        action: AuditAction,
        change: Callable[[GrantKey, AgentGrant | None], AgentGrant],
        *,
        debug_only: bool,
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
                    previous = tx.grants.get_grant_record(key)
                    if debug_only:
                        if tx.agents.get_agent(agent_id) is None:
                            raise LookupError("Agent 不存在")
                        if (
                            previous
                            and previous.active_at(self._clock())
                            and previous.actions - _DEBUG_ACTIONS
                        ):
                            raise InvalidGrant("不能覆盖其他 Agent 动作")
                    grant = change(key, previous)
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
