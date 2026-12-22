import logging
from collections.abc import Callable
from dataclasses import dataclass

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
    record_audit,
)
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.authorization.service import has_agent_action
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.interfaces.submission import (
    Message,
    RunEvent,
    Session,
    SessionCursor,
    SessionPage,
    SubmissionDenied,
)


def _validate_page(after_sequence: int, limit: int) -> None:
    if type(after_sequence) is not int or after_sequence < 0:
        raise ValueError("历史游标须为非负整数")
    if type(limit) is not int or limit < 1:
        raise ValueError("分页大小须为正整数")


def _can_read(tx: Transaction, context: CallContext, session_id: str) -> bool:
    session = tx.sessions.get_session(session_id)
    return (
        session is not None
        and session.allows_actor(context)
        and has_agent_action(tx.grants, context, session.agent_id, AgentAction.READ_OWN_HISTORY)
    )


@dataclass(frozen=True, slots=True)
class HistoryService:
    storage: Storage
    require_persistent_audit: bool = False

    def list_sessions(
        self,
        context: CallContext,
        *,
        principal_id: str | None = None,
        cursor: SessionCursor | None = None,
        limit: int = 50,
    ) -> SessionPage:
        """按最近提交倒序列出获准会话。翻页沿用首次查询的顺序，每页重查授权。"""
        _validate_page(0, limit)
        owner = context.principal_id if principal_id is None else principal_id
        allowed = owner == context.principal_id or (
            context.principal_kind == PrincipalKind.USER
            and "session.manage_all" in context.permissions
        )

        def read(tx: Transaction) -> SessionPage:
            items: list[Session] = []
            last = None
            for session, position in tx.sessions.recent_sessions(
                context.principal_kind, owner, context.scope, cursor
            ):
                if not _can_read(tx, context, session.session_id):
                    continue
                if len(items) == limit:
                    return SessionPage(tuple(items), last)
                items.append(session)
                last = position
            return SessionPage(tuple(items), None)

        target = f"sessions:{owner}" if valid_identifier(owner) else "sessions"
        return self._read(context, AuditAction.SESSION_LIST, target, lambda tx: allowed, read)

    def list_messages(
        self, session_id: str, context: CallContext, *, after_sequence: int = 0, limit: int = 50
    ) -> tuple[Message, ...]:
        """从上一页末条消息序号之后继续，不依赖原生历史能否恢复。"""
        _validate_page(after_sequence, limit)
        return self._read(
            context,
            AuditAction.SESSION_MESSAGES,
            session_id,
            lambda tx: _can_read(tx, context, session_id),
            lambda tx: tx.sessions.message_page(session_id, after_sequence, limit),
        )

    def list_events(
        self, run_id: str, context: CallContext, *, after_sequence: int = 0, limit: int = 50
    ) -> tuple[RunEvent, ...]:
        """只读已提交的事件，不等待后续片段。"""
        _validate_page(after_sequence, limit)

        def allowed(tx: Transaction) -> bool:
            run = tx.runs.get_run(run_id)
            return run is not None and _can_read(tx, context, run.session_id)

        return self._read(
            context,
            AuditAction.RUN_HISTORY,
            run_id,
            allowed,
            lambda tx: tx.runs.event_page(run_id, after_sequence, limit),
        )

    def _read[T](
        self,
        context: CallContext,
        action: AuditAction,
        target: str,
        allowed: Callable[[Transaction], bool],
        read: Callable[[Transaction], T],
    ) -> T:
        identifier = target if valid_identifier(target) else None

        def event(
            *,
            decision: AuditDecision | None = None,
            result: AuditResult | None = None,
            reason: AuditReason | None = None,
        ) -> AuditEvent:
            return AuditEvent(
                context,
                action,
                identifier or "sessions",
                decision=decision,
                result=result,
                reason_code=reason,
                session_id=identifier if action == AuditAction.SESSION_MESSAGES else None,
                run_id=identifier if action == AuditAction.RUN_HISTORY else None,
            )

        if self.require_persistent_audit and not self.storage.persistent_audit:
            logging.getLogger(__name__).error(
                "历史读取缺少持久审计 action=%s request_id=%s", action, context.request_id
            )
            record_audit(
                self.storage.transaction,
                event(decision=AuditDecision.DENY, reason=AuditReason.STORAGE_FAILURE),
            )
            raise PermissionError("历史读取需要持久审计")

        try:
            with self.storage.transaction() as tx:
                permitted = identifier is not None and allowed(tx)
            record_audit(
                self.storage.transaction,
                event(
                    decision=AuditDecision.ALLOW if permitted else AuditDecision.DENY,
                    reason=None if permitted else AuditReason.PERMISSION_DENIED,
                ),
            )
        except Exception:
            record_audit(
                self.storage.transaction,
                event(result=AuditResult.FAILURE, reason=AuditReason.STORAGE_FAILURE),
            )
            raise
        if not permitted:
            raise PermissionError("无权读取历史")

        try:
            with self.storage.transaction() as tx:
                if not allowed(tx):
                    raise SubmissionDenied("历史读取权限已失效")
                page = read(tx)
                append_audit(tx, event(result=AuditResult.SUCCESS))
            return page
        except Exception as error:
            if isinstance(error, SubmissionDenied):
                reason = AuditReason.PERMISSION_DENIED
            else:
                reason = AuditReason.STORAGE_FAILURE
                logging.getLogger(__name__).error(
                    "历史读取或结果审计提交失败 action=%s request_id=%s", action, context.request_id
                )
            record_audit(self.storage.transaction, event(result=AuditResult.FAILURE, reason=reason))
            raise
