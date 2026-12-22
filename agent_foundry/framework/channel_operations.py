from collections.abc import Callable

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
    record_audit,
)
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.storage import Storage, Transaction


def manage_channel[T](
    storage: Storage,
    context: CallContext,
    action: AuditAction,
    target: str,
    operation: Callable[[Transaction], T],
) -> T:
    """先独立记录鉴权决定，成功结果与业务操作共同提交。"""
    allowed = "bot.manage" in context.permissions
    # 在确认实例属于当前范围前，不把请求中的原始标识写入审计。
    safe_target = "channel_instances"
    record_audit(
        storage.transaction,
        AuditEvent(
            context,
            action,
            safe_target,
            decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
            reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
        ),
    )
    if not allowed:
        raise PermissionError("缺少 bot.manage 权限")
    try:
        with storage.transaction() as tx:
            result = operation(tx)
            append_audit(tx, AuditEvent(context, action, target, result=AuditResult.SUCCESS))
            return result
    except Exception as error:
        reason = AuditReason.STORAGE_FAILURE
        if isinstance(error, LookupError):
            reason = AuditReason.NOT_FOUND
        elif isinstance(error, ValueError):
            reason = AuditReason.INVALID_CONFIG
        record_audit(
            storage.transaction,
            AuditEvent(
                context, action, safe_target, result=AuditResult.FAILURE, reason_code=reason
            ),
        )
        raise
