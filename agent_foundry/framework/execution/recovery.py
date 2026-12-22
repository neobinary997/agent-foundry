from datetime import UTC, datetime

from agent_foundry.framework.audit import (
    AuditAction,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
)
from agent_foundry.framework.authorization import CallContext, PrincipalKind
from agent_foundry.framework.interfaces.storage import Transaction


def recover_interrupted_runs(tx: Transaction) -> None:
    """只收尾已确认失去执行者的占用，不重新调度请求。"""
    for run in tx.runs.recoverable_runs():
        session = tx.sessions.get_session(run.session_id)
        if session is None or session.active_run_id != run.run_id:
            raise RuntimeError("恢复执行时会话占用不匹配")
        if run.ended_at is None:
            reason = AuditReason.CANCELLED if run.started_at is None else AuditReason.EXECUTOR_LOST
            tx.runs.finish_run(run.run_id, datetime.now(UTC), error_code=reason)
        elif not run.defers_session_release:
            raise RuntimeError("已结束的执行仍占用会话")

        # 追问在启动事务中已消耗映射。未启动的保留原映射，取消清理中断的只释放占用。
        tx.sessions.release_session(run.session_id, run.run_id, reply=None, mapping=None)
        append_audit(
            tx,
            AuditEvent(
                CallContext(
                    PrincipalKind.SERVICE, "startup", session.scope, frozenset(), run.request_id
                ),
                AuditAction.RUN_RECOVER,
                run.run_id,
                result=AuditResult.SUCCESS,
                reason_code=AuditReason.EXECUTOR_LOST,
                session_id=run.session_id,
                run_id=run.run_id,
            ),
        )
