import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Never

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from agent_foundry.framework.authorization import AgentAction, CallContext, GrantKey
from agent_foundry.framework.authorization.grants import InvalidGrant, valid_identifier
from agent_foundry.framework.execution import RuntimeRegistry
from agent_foundry.framework.interfaces.agents import Draft
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.resources import ResourceCatalog

from .registry import AgentRegistry, DraftConfigurationError, DraftNotFound, NoRelease


class _AccessRevoked(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class DraftAgent:
    agent_id: str
    version: int
    engine: str
    resource_id: str
    provider_revision: int
    application_revision: str
    configuration_fingerprint: str


class AgentFactory:
    def __init__(
        self,
        storage: Storage,
        runtimes: RuntimeRegistry,
        handler_requirements: Callable[[str], frozenset[str] | None],
    ) -> None:
        self._storage = storage
        self._runtimes = runtimes
        self._handler_requirements = handler_requirements

    @staticmethod
    def _can_invoke(tx: Transaction, context: CallContext, agent_id: str) -> bool:
        key = GrantKey(context.principal_kind, context.principal_id, context.scope, agent_id)
        grant = tx.grants.get_grant(key)
        return grant is not None and AgentAction.INVOKE in grant.actions

    def list_agents(self, context: CallContext) -> tuple[str, ...]:
        with self._storage.transaction() as tx:
            return AgentRegistry(tx.agents).list_released(
                lambda agent_id: self._can_invoke(tx, context, agent_id)
            )

    def get_agent(self, agent_id: str, context: CallContext) -> Never:
        try:
            with self._storage.transaction() as tx:
                allowed = self._can_invoke(tx, context, agent_id)
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.AGENT_GET,
                    agent_id,
                    decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                    reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
                ),
            )
            if allowed:
                with self._storage.transaction() as tx:
                    if not self._can_invoke(tx, context, agent_id):
                        raise _AccessRevoked("缺少 agent.invoke 授权")
                    AgentRegistry(tx.agents).resolve_release(agent_id)
        except Exception as error:
            reason = AuditReason.STORAGE_FAILURE
            if isinstance(error, NoRelease):
                reason = AuditReason.NO_RELEASE
            elif isinstance(error, _AccessRevoked):
                reason = AuditReason.PERMISSION_DENIED
            elif isinstance(error, InvalidGrant):
                reason = AuditReason.INVALID_CONFIG
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.AGENT_GET,
                    agent_id if valid_identifier(agent_id) else "agents",
                    result=AuditResult.FAILURE,
                    reason_code=reason,
                ),
            )
            raise
        raise PermissionError("缺少 agent.invoke 授权")

    def get_draft_agent(self, draft: Draft, context: CallContext) -> DraftAgent:
        target = "drafts"
        try:
            if not isinstance(draft, Draft) or not valid_identifier(draft.agent_id):
                raise DraftConfigurationError(AuditReason.INVALID_CONFIG, "草稿标识无效")
            target = draft.agent_id
            key = GrantKey(context.principal_kind, context.principal_id, context.scope, target)
            with self._storage.transaction() as tx:
                grant = tx.grants.get_grant(key)
            allowed = grant is not None and AgentAction.DEBUG in grant.actions
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.DRAFT_DEBUG,
                    target,
                    decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                    reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
                ),
            )
            if allowed:
                entry = self._load(key, draft.version)
                record_audit(
                    self._storage.transaction,
                    AuditEvent(
                        context, AuditAction.DRAFT_DEBUG, target, result=AuditResult.SUCCESS
                    ),
                )
                return entry
        except Exception as error:
            reason = AuditReason.STORAGE_FAILURE
            if isinstance(error, DraftConfigurationError):
                reason = error.reason
            elif isinstance(error, _AccessRevoked):
                reason = AuditReason.PERMISSION_DENIED
            elif isinstance(error, DraftNotFound):
                reason = AuditReason.NOT_FOUND
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.DRAFT_DEBUG,
                    target,
                    result=AuditResult.FAILURE,
                    reason_code=reason,
                ),
            )
            raise
        raise PermissionError("缺少 agent.debug 授权")

    def _load(self, key: GrantKey, version: int) -> DraftAgent:
        with self._storage.transaction() as tx:
            # 访问决定已独立提交，读取配置前再次核对有效授权。
            grant = tx.grants.get_grant(key)
            if grant is None or AgentAction.DEBUG not in grant.actions:
                raise _AccessRevoked("缺少 agent.debug 授权")
            stored = AgentRegistry(tx.agents).resolve_draft(key.agent_id, version)
            return self._assemble(tx, stored, key.scope)

    def _assemble(self, tx: Transaction, stored: Draft, scope: str) -> DraftAgent:
        if not stored.instructions or not stored.instructions.strip():
            raise DraftConfigurationError(AuditReason.MISSING_INSTRUCTIONS, "缺少角色指令")
        if not stored.engine or not stored.engine.strip():
            raise DraftConfigurationError(AuditReason.ENGINE_UNAVAILABLE, "未指定引擎")
        try:
            runtime = self._runtimes.resolve(stored.engine)
        except KeyError:
            raise DraftConfigurationError(AuditReason.ENGINE_UNAVAILABLE, "引擎未登记") from None
        if len(stored.resources) != 1:
            raise DraftConfigurationError(AuditReason.MODEL_REQUIRED, "调试需绑定一个模型服务")
        (binding,) = stored.resources
        provider = ResourceCatalog.resolve_binding(tx.resources, scope, binding)
        if provider is None:
            raise DraftConfigurationError(AuditReason.MODEL_UNAVAILABLE, "模型服务修订不可用")
        capabilities = runtime.capabilities
        if provider.config.protocol not in capabilities.protocols:
            raise DraftConfigurationError(AuditReason.PROTOCOL_MISMATCH, "模型协议与引擎不匹配")
        if not stored.application_revision or not stored.application_revision.strip():
            raise DraftConfigurationError(AuditReason.HANDLER_UNAVAILABLE, "缺少应用处理器修订")
        required = self._handler_requirements(stored.application_revision)
        if required is None:
            raise DraftConfigurationError(AuditReason.HANDLER_UNAVAILABLE, "应用处理器修订不可用")
        supported = {
            "streaming": capabilities.streaming,
            "tools": capabilities.tools,
            "skills": capabilities.skills,
            "recovery": capabilities.recovery,
        }
        if any(not supported.get(name) for name in required):
            raise DraftConfigurationError(AuditReason.CAPABILITY_MISSING, "引擎能力不足")
        content = json.dumps(
            (
                stored.agent_id,
                stored.version,
                stored.instructions,
                stored.engine,
                stored.application_revision,
                sorted(required),
                binding,
                provider.digest,
            ),
            separators=(",", ":"),
        )
        return DraftAgent(
            stored.agent_id,
            stored.version,
            stored.engine,
            provider.resource_id,
            provider.revision,
            stored.application_revision,
            hashlib.sha256(content.encode()).hexdigest(),
        )
