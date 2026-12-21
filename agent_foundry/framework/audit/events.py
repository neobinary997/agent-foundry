import re
from dataclasses import InitVar, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from agent_foundry.framework.authorization import CallContext, PrincipalKind


class AuditAction(StrEnum):
    AGENT_CREATE = "agent.create"
    AUDIT_READ = "audit.read"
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
    PERMISSION_DENIED = "permission_denied"
    INVALID_CONFIG = "invalid_config"
    STORAGE_FAILURE = "storage_failure"
    NOT_FOUND = "not_found"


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
    audit_id: str = field(kw_only=True, default_factory=lambda: uuid4().hex)
    occurred_at: datetime = field(kw_only=True, default_factory=lambda: datetime.now(UTC))
    principal_kind: PrincipalKind = field(init=False)
    principal_id: str = field(init=False)
    scope: str = field(init=False)
    request_id: str = field(init=False)

    def __post_init__(self, context: CallContext) -> None:
        if (self.decision is None) == (self.result is None):
            raise ValueError("每条审计仅记录一次授权决定或操作结果")
        if (
            not isinstance(self.action, AuditAction)
            or (self.reason_code is not None and not isinstance(self.reason_code, AuditReason))
            or (self.decision is not None and not isinstance(self.decision, AuditDecision))
            or (self.result is not None and not isinstance(self.result, AuditResult))
        ):
            raise ValueError("审计只接受预定义的动作、原因码、决定和结果")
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
