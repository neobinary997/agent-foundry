import re
from dataclasses import InitVar, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from agent_foundry.framework.authorization import (
    AgentAction,
    AgentGrant,
    CallContext,
    PrincipalKind,
)


class AuditAction(StrEnum):
    CHANNEL_ENABLE = "channel.enable"
    CHANNEL_DISABLE = "channel.disable"
    CHANNEL_RECONNECT = "channel.reconnect"
    CHANNEL_TEST = "channel.test"
    CHANNEL_CREATE = "channel.create"
    CHANNEL_READ = "channel.read"
    CHANNEL_UPDATE = "channel.update"
    CHANNEL_CREDENTIAL_REPLACE = "channel.credential_replace"
    MAPPING_READ = "channel.mapping_read"
    MAPPING_BIND = "channel.mapping_bind"
    MAPPING_CHANGE = "channel.mapping_change"
    MAPPING_UNBIND = "channel.mapping_unbind"
    CHANNEL_ACCESS = "channel.access"
    AGENT_GRANT_READ = "agent.grant_read"
    AGENT_GRANT = "agent.grant"
    AGENT_REVOKE = "agent.revoke"
    AGENT_CREATE = "agent.create"
    AGENT_GET = "agent.get"
    BOT_BIND = "bot.bind"
    BOT_RESOLVE = "bot.resolve"
    DRAFT_READ = "draft.read"
    DRAFT_SAVE = "draft.save"
    DRAFT_DEBUG = "draft.debug"
    SESSION_LIST = "session.list"
    SESSION_MESSAGES = "session.messages"
    SESSION_RUNS = "session.runs"
    SESSION_GET = "session.get"
    RUN_HISTORY = "run.history"
    RUN_LOOKUP = "run.lookup"
    RUN_EVENTS = "run.events"
    RUN_GET = "run.get"
    RUN_WAIT = "run.wait"
    RUN_CANCEL = "run.cancel"
    RUN_EXECUTE = "run.execute"
    RUN_RECOVER = "run.recover"
    RUN_SUBMIT = "run.submit"
    AUDIT_READ = "audit.read"
    PROVIDER_TEST = "provider.test"
    PROVIDER_SAVE = "provider.save"
    PROVIDER_READ = "provider.read"


class AuditDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


class AuditResult(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    UNKNOWN = "unknown"


class AuditReason(StrEnum):
    DISCONNECTED = "disconnected"
    UNAUTHENTICATED = "unauthenticated"
    PERMISSION_DENIED = "permission_denied"
    QUEUE_CLOSED = "queue_closed"
    CANCELLED = "cancelled"
    RUN_TIMEOUT = "run_timeout"
    QUEUE_TIMEOUT = "queue_timeout"
    CAPACITY_EXCEEDED = "capacity_exceeded"
    INVALID_INPUT = "invalid_input"
    INVALID_CONFIG = "invalid_config"
    STORAGE_FAILURE = "storage_failure"
    NOT_FOUND = "not_found"
    NO_RELEASE = "no_release"
    CONFLICT = "conflict"
    MISSING_INSTRUCTIONS = "missing_instructions"
    AGENT_DISABLED = "agent_disabled"
    HISTORY_UNAVAILABLE = "history_unavailable"
    REPLY_UNAVAILABLE = "reply_unavailable"
    ENGINE_FAILURE = "engine_failure"
    EXECUTOR_LOST = "executor_lost"
    VERIFICATION_FAILURE = "verification_failure"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    MODEL_REQUIRED = "model_required"
    MODEL_UNAVAILABLE = "model_unavailable"
    PROTOCOL_MISMATCH = "protocol_mismatch"
    HANDLER_UNAVAILABLE = "handler_unavailable"
    CAPABILITY_MISSING = "capability_missing"


@dataclass(frozen=True, slots=True)
class AuditEvent:
    context: InitVar[CallContext]
    action: AuditAction
    target_id: str
    decision: AuditDecision | None = None
    result: AuditResult | None = None
    reason_code: AuditReason | None = None
    session_id: str | None = None
    run_id: str | None = None
    grant: InitVar[AgentGrant | None] = field(kw_only=True, default=None)
    grant_id: str | None = field(init=False, default=None)
    grant_expires_at: datetime | None = field(init=False, default=None)
    grant_revoked: bool = field(init=False, default=False)
    granted_actions: frozenset[AgentAction] = field(init=False, default=frozenset())
    audit_id: str = field(kw_only=True, default_factory=lambda: uuid4().hex)
    occurred_at: datetime = field(kw_only=True, default_factory=lambda: datetime.now(UTC))
    principal_kind: PrincipalKind = field(init=False)
    principal_id: str = field(init=False)
    scope: str = field(init=False)
    request_id: str = field(init=False)

    def __post_init__(self, context: CallContext, grant: AgentGrant | None) -> None:
        if (self.decision is None) == (self.result is None):
            raise ValueError("每条审计仅记录一次授权决定或操作结果")
        if (
            not isinstance(self.action, AuditAction)
            or (self.reason_code is not None and not isinstance(self.reason_code, AuditReason))
            or (self.decision is not None and not isinstance(self.decision, AuditDecision))
            or (self.result is not None and not isinstance(self.result, AuditResult))
        ):
            raise ValueError("审计只接受预定义的动作、原因码、决定和结果")
        if (
            self.action in (AuditAction.AGENT_GRANT, AuditAction.AGENT_REVOKE)
            and self.result == AuditResult.SUCCESS
        ):
            if (
                not isinstance(grant, AgentGrant)
                or grant.key.scope != context.scope
                or grant.key.agent_id != self.target_id
                or grant.revoked != (self.action == AuditAction.AGENT_REVOKE)
            ):
                raise ValueError("授权成功审计须关联当前范围和 Agent 的授权快照")
            # 通过稳定的授权 ID 追溯主体，不复制管理请求中的受授主体原文。
            object.__setattr__(self, "grant_expires_at", grant.expires_at)
            object.__setattr__(self, "grant_revoked", grant.revoked)
            object.__setattr__(self, "grant_id", grant.grant_id)
            object.__setattr__(self, "granted_actions", grant.actions)
        elif grant is not None:
            raise ValueError("只有授权成功审计可关联授权快照")
        if self.occurred_at.utcoffset() is None:
            raise ValueError("审计时间必须包含时区")
        for identifier in (self.audit_id, self.target_id, self.session_id, self.run_id):
            if identifier is not None and not re.fullmatch(r"[a-zA-Z0-9_.:-]+", identifier):
                raise ValueError("审计目标与关联标识不允许包含正文或载荷")
        object.__setattr__(self, "principal_kind", context.principal_kind)
        object.__setattr__(self, "principal_id", context.principal_id)
        object.__setattr__(self, "scope", context.scope)
        object.__setattr__(self, "request_id", context.request_id)

    @classmethod
    def query_decision(cls, context: CallContext) -> "AuditEvent":
        allowed = "audit.read" in context.permissions
        return cls(
            context,
            action=AuditAction.AUDIT_READ,
            target_id="audit_logs",
            decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
            reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
        )
