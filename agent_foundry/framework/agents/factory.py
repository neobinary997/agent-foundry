import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from typing import Never
from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
    record_audit,
)
from agent_foundry.framework.authorization import AgentAction, CallContext, GrantKey
from agent_foundry.framework.authorization.grants import InvalidGrant, valid_identifier
from agent_foundry.framework.authorization.service import has_agent_action
from agent_foundry.framework.execution import RuntimeRegistry
from agent_foundry.framework.execution.submission import (
    PendingRuns,
    QueueClosed,
    ResolvedDraft,
    RunHandle,
)
from agent_foundry.framework.interfaces.agents import Draft, DraftBinding
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.interfaces.submission import (
    CapacityExceeded,
    RecoveryMapping,
    SessionConflict,
    SubmissionDenied,
)
from agent_foundry.framework.resources import ResourceCatalog

from .registry import AgentRegistry, DraftConfigurationError, DraftNotFound, NoRelease


class _AccessRevoked(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class DraftAgent(DraftBinding):
    _submit: Callable[["DraftAgent", str, CallContext, bool], RunHandle] | None = field(
        default=None, compare=False, repr=False
    )

    async def execute(
        self, message: str, context: CallContext, *, require_reply: bool = False
    ) -> RunHandle:
        if self._submit is None:
            raise RuntimeError("请重新装配调试入口")
        return self._submit(self, message, context, require_reply)

    def __reduce__(self) -> tuple[type["DraftAgent"], tuple[object, ...]]:
        # 进程间只传递绑定元数据，接收方须按自己的当前权限重新装配。
        return DraftAgent, tuple(getattr(self, item.name) for item in fields(DraftBinding))


@dataclass(frozen=True, slots=True)
class SessionAgent(DraftBinding):
    session_id: str
    _submit: Callable[["SessionAgent", str, str, CallContext, bool], RunHandle] = field(
        compare=False, repr=False
    )

    async def resume(
        self, session_id: str, message: str, context: CallContext, *, require_reply: bool = False
    ) -> RunHandle:
        return self._submit(self, session_id, message, context, require_reply)


class AgentFactory:
    def __init__(
        self,
        storage: Storage,
        runtimes: RuntimeRegistry,
        handler_requirements: Callable[[str], frozenset[str] | None],
        prepare: Callable[[str, str], str],
        pending: PendingRuns,
        verify: Callable[[str, str], str],
    ) -> None:
        self._storage = storage
        self._runtimes = runtimes
        self._handler_requirements = handler_requirements
        self._prepare = prepare
        self._pending = pending
        self._verify = verify

    @staticmethod
    def _can_invoke(tx: Transaction, context: CallContext, agent_id: str) -> bool:
        return has_agent_action(tx.grants, context, agent_id, AgentAction.INVOKE)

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

    @contextmanager
    def _debug_access(
        self, context: CallContext, action: AuditAction, target: str, owner: GrantKey | None = None
    ) -> Iterator[GrantKey]:
        try:
            with self._storage.transaction() as tx:
                agent_id = target
                session_allowed = True
                if action == AuditAction.SESSION_GET:
                    session = tx.sessions.get_session(target)
                    session_allowed = session is not None and session.allows_actor(context)
                    if session is not None:
                        agent_id = session.agent_id
                key = GrantKey(
                    context.principal_kind, context.principal_id, context.scope, agent_id
                )
                can_debug = has_agent_action(tx.grants, context, agent_id, AgentAction.DEBUG)
            allowed = session_allowed and (owner is None or owner == key) and can_debug
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    action,
                    target,
                    decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                    reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
                ),
            )
            if allowed:
                yield key
                return
        except Exception as error:
            reason = AuditReason.STORAGE_FAILURE
            if isinstance(error, DraftConfigurationError):
                reason = error.reason
            elif isinstance(error, (_AccessRevoked, SubmissionDenied)):
                reason = AuditReason.PERMISSION_DENIED
            elif isinstance(error, SessionConflict):
                reason = AuditReason.CONFLICT
            elif isinstance(error, NativeHistoryUnavailable):
                reason = AuditReason.HISTORY_UNAVAILABLE
            elif isinstance(error, QueueClosed):
                reason = AuditReason.QUEUE_CLOSED
            elif isinstance(error, CapacityExceeded):
                reason = AuditReason.CAPACITY_EXCEEDED
            elif isinstance(error, DraftNotFound):
                reason = AuditReason.NOT_FOUND
            elif isinstance(error, InvalidGrant):
                reason = AuditReason.INVALID_CONFIG
            record_audit(
                self._storage.transaction,
                AuditEvent(context, action, target, result=AuditResult.FAILURE, reason_code=reason),
            )
            raise
        raise PermissionError("缺少 agent.debug 授权")

    def get_draft_agent(self, draft: Draft, context: CallContext) -> DraftAgent:
        if not isinstance(draft, Draft) or not valid_identifier(draft.agent_id):
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.DRAFT_DEBUG,
                    "drafts",
                    result=AuditResult.FAILURE,
                    reason_code=AuditReason.INVALID_CONFIG,
                ),
            )
            raise DraftConfigurationError(AuditReason.INVALID_CONFIG, "草稿标识无效")
        with self._debug_access(context, AuditAction.DRAFT_DEBUG, draft.agent_id) as key:
            with self._storage.transaction() as tx:
                entry = self._resolve(tx, context, key, draft.version).binding
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context, AuditAction.DRAFT_DEBUG, key.agent_id, result=AuditResult.SUCCESS
                ),
            )
            return replace(
                entry,
                _submit=lambda agent, message, caller, require_reply: self._execute(
                    entry, key, agent == entry, message, caller, require_reply=require_reply
                ),
            )

    def get_session_agent(self, session_id: str, context: CallContext) -> SessionAgent:
        target = session_id if valid_identifier(session_id) else "sessions"
        with self._debug_access(context, AuditAction.SESSION_GET, target) as key:
            with self._storage.transaction() as tx:
                session = tx.sessions.get_session(session_id)
                if session is None or not session.allows_actor(context):
                    raise _AccessRevoked("无权访问会话")
                binding = self._resolve(tx, context, key, session.version).binding
                if (
                    session.purpose != "debug"
                    or session.application_revision != binding.application_revision
                    or session.configuration_fingerprint != binding.configuration_fingerprint
                ):
                    raise DraftConfigurationError(AuditReason.INVALID_CONFIG, "原会话绑定不匹配")
                self._mapping(tx, session_id, binding)
                append_audit(
                    tx,
                    AuditEvent(
                        context,
                        AuditAction.SESSION_GET,
                        session_id,
                        result=AuditResult.SUCCESS,
                        session_id=session_id,
                    ),
                )

            def submit(
                agent: SessionAgent,
                sid: str,
                message: str,
                caller: CallContext,
                require_reply: bool,
            ) -> RunHandle:
                return self._execute(
                    binding,
                    key,
                    agent == entry and sid == session_id,
                    message,
                    caller,
                    session_id,
                    require_reply=require_reply,
                )

            entry = SessionAgent(
                binding.agent_id,
                binding.version,
                binding.engine,
                binding.resource_id,
                binding.provider_revision,
                binding.application_revision,
                binding.configuration_fingerprint,
                session_id,
                submit,
            )
            return entry

    @staticmethod
    def _mapping(tx: Transaction, session_id: str, binding: DraftBinding) -> RecoveryMapping:
        session = tx.sessions.get_session(session_id)
        if session is None or session.active_run_id is not None:
            raise SessionConflict("会话已被占用")
        mapping = tx.sessions.get_recovery_mapping(session_id)
        if mapping is None or mapping.engine != binding.engine:
            raise NativeHistoryUnavailable("原生会话映射不可用")
        return mapping

    @staticmethod
    def _check_input(message: str) -> None:
        if type(message) is not str or not message.strip():
            raise DraftConfigurationError(AuditReason.INVALID_INPUT, "消息须为非空文本")
        # 编码异常持有原文，退出异常处理后再向调用方报告。
        try:
            message.encode()
        except UnicodeEncodeError:
            error = DraftConfigurationError(AuditReason.INVALID_INPUT, "消息编码无效")
        else:
            return
        raise error

    def _execute(
        self,
        binding: DraftAgent,
        owner: GrantKey,
        matches: bool,
        message: str,
        context: CallContext,
        session_id: str | None = None,
        *,
        require_reply: bool,
    ) -> RunHandle:
        if not valid_identifier(context.request_id):
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    replace(context, request_id=uuid4().hex),
                    AuditAction.RUN_SUBMIT,
                    owner.agent_id,
                    result=AuditResult.FAILURE,
                    reason_code=AuditReason.INVALID_INPUT,
                ),
            )
            raise DraftConfigurationError(AuditReason.INVALID_INPUT, "请求标识无效")
        with self._debug_access(context, AuditAction.RUN_SUBMIT, owner.agent_id, owner) as key:

            def resolve(tx: Transaction) -> ResolvedDraft[DraftAgent]:
                if (
                    GrantKey(
                        context.principal_kind,
                        context.principal_id,
                        context.scope,
                        binding.agent_id,
                    )
                    != owner
                ):
                    raise _AccessRevoked("调试入口不属于当前主体或范围")
                if session_id is not None:
                    session = tx.sessions.get_session(session_id)
                    if session is None or not session.allows_actor(context):
                        raise _AccessRevoked("无权访问会话")
                current = self._resolve(tx, context, key, binding.version)
                if not matches or current.binding != binding:
                    raise DraftConfigurationError(AuditReason.INVALID_CONFIG, "调试入口绑定不匹配")
                return current

            self._check_input(message)
            if require_reply and not self._pending.can_deliver_reply:
                raise DraftConfigurationError(
                    AuditReason.REPLY_UNAVAILABLE, "当前留存策略不允许交付回复正文"
                )
            with self._storage.transaction() as tx:
                registered = resolve(tx).runtime
                mapping = None if session_id is None else self._mapping(tx, session_id, binding)
                self._pending.check_capacity(tx)
            try:
                prepared = self._prepare(binding.application_revision, message)
            except Exception:
                prepared = None
            if prepared is None:
                raise DraftConfigurationError(AuditReason.INVALID_INPUT, "输入预处理失败")
            self._check_input(prepared)
            if mapping is None:
                runtime = registered.for_turn()
            else:
                if not registered.capabilities.recovery:
                    raise DraftConfigurationError(AuditReason.CAPABILITY_MISSING, "引擎不支持恢复")
                runtime = registered.for_recovery(mapping.session_id, mapping.native_session_id)
            if runtime is registered or runtime.capabilities != registered.capabilities:
                raise DraftConfigurationError(AuditReason.CAPABILITY_MISSING, "引擎未正确隔离")
            return self._pending.submit(
                self._storage, owner, context, prepared, runtime, resolve, self._verify, mapping
            )

    def _resolve(
        self, tx: Transaction, context: CallContext, key: GrantKey, version: int
    ) -> ResolvedDraft[DraftAgent]:
        # 访问决定已独立提交，读取配置前再次核对有效授权。
        if not has_agent_action(tx.grants, context, key.agent_id, AgentAction.DEBUG):
            raise _AccessRevoked("缺少 agent.debug 授权")
        stored = AgentRegistry(tx.agents).resolve_draft(key.agent_id, version)
        return self._assemble(tx, stored, key.scope)

    def _assemble(self, tx: Transaction, stored: Draft, scope: str) -> ResolvedDraft[DraftAgent]:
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
        entry = DraftAgent(
            stored.agent_id,
            stored.version,
            stored.engine,
            provider.resource_id,
            provider.revision,
            stored.application_revision,
            hashlib.sha256(content.encode()).hexdigest(),
        )
        return ResolvedDraft(entry, runtime, stored.instructions, provider.config)
