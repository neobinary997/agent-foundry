import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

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
from agent_foundry.framework.authorization.service import has_agent_action, has_history_access
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.interfaces.submission import (
    Message,
    Run,
    RunEvent,
    Session,
    SessionCursor,
    SessionPage,
    SubmissionDenied,
)
from agent_foundry.framework.interfaces.usage import UsageRecord

FailureStage = Literal["queue", "authorization", "storage", "engine", "verification", "execution"]


def _validate_page(after_sequence: int, limit: int) -> None:
    if type(after_sequence) is not int or after_sequence < 0:
        raise ValueError("历史游标须为非负整数")
    if type(limit) is not int or limit < 1:
        raise ValueError("分页大小须为正整数")


def _readable_session(tx: Transaction, context: CallContext, session_id: str) -> Session | None:
    session = tx.sessions.get_session(session_id)
    if (
        session is not None
        and session.allows_actor(context)
        and has_agent_action(tx.grants, context, session.agent_id, AgentAction.READ_OWN_HISTORY)
    ):
        return session
    return None


def _readable_run(tx: Transaction, context: CallContext, run_id: str) -> Run | None:
    run = tx.runs.get_run(run_id)
    if run is None or _readable_session(tx, context, run.session_id) is None:
        return None
    return run


@dataclass(frozen=True, slots=True)
class RunRecord:
    agent_id: str
    version: int
    run: Run

    @property
    def failure_stage(self) -> FailureStage | None:
        match self.run.error_code:
            case AuditReason.QUEUE_TIMEOUT:
                return "queue"
            case AuditReason.PERMISSION_DENIED:
                return "authorization"
            case AuditReason.STORAGE_FAILURE:
                return "storage"
            case AuditReason.ENGINE_FAILURE:
                return "engine"
            case AuditReason.VERIFICATION_FAILURE:
                return "verification"
            case AuditReason.RUN_TIMEOUT | AuditReason.EXECUTOR_LOST:
                return "execution"
            case _:
                return None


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

        def read(tx: Transaction, owner: str) -> SessionPage:
            items: list[Session] = []
            last = None
            for session, position in tx.sessions.recent_sessions(
                context.principal_kind, owner, context.scope, cursor
            ):
                if _readable_session(tx, context, session.session_id) is None:
                    continue
                if len(items) == limit:
                    return SessionPage(tuple(items), last)
                items.append(session)
                last = position
            return SessionPage(tuple(items), None)

        target = f"sessions:{owner}" if valid_identifier(owner) else "sessions"
        return self._read(
            context, AuditAction.SESSION_LIST, target, lambda tx: owner if allowed else None, read
        )

    def recent_runs(self, context: CallContext, *, limit: int) -> tuple[RunRecord, ...]:
        """仅返回本人执行，管理他人会话的权限不扩大工作台摘要。"""
        _validate_page(0, limit)

        def read(tx: Transaction, owner: CallContext) -> tuple[RunRecord, ...]:
            records: list[RunRecord] = []
            for run in reversed(tx.runs.list_runs()):
                session = _readable_session(tx, owner, run.session_id)
                if session is None or session.principal_id != owner.principal_id:
                    continue
                records.append(RunRecord(session.agent_id, session.version, run))
                if len(records) == limit:
                    break
            return tuple(records)

        return self._read(
            context,
            AuditAction.SESSION_LIST,
            "recent_runs",
            lambda tx: context if has_history_access(tx, context) else None,
            read,
        )

    def list_messages(
        self, session_id: str, context: CallContext, *, after_sequence: int = 0, limit: int = 50
    ) -> tuple[Message, ...]:
        """从上一页末条消息序号之后继续，不依赖原生历史能否恢复。"""
        _validate_page(after_sequence, limit)
        return self._read(
            context,
            AuditAction.SESSION_MESSAGES,
            session_id,
            lambda tx: _readable_session(tx, context, session_id),
            lambda tx, session: tx.sessions.message_page(session.session_id, after_sequence, limit),
        )

    def list_runs(self, session_id: str, context: CallContext) -> tuple[RunRecord, ...]:
        """按提交顺序列出执行，沿用会话固定的 Agent 修订。"""
        return self._read(
            context,
            AuditAction.SESSION_RUNS,
            session_id,
            lambda tx: _readable_session(tx, context, session_id),
            lambda tx, session: tuple(
                RunRecord(session.agent_id, session.version, run)
                for run in tx.runs.list_runs()
                if run.session_id == session.session_id
            ),
        )

    def get_run_by_request(self, request_id: str, context: CallContext) -> RunRecord:
        """请求须唯一定位到获准执行，查无记录和无权访问均拒绝。"""

        def lookup(tx: Transaction) -> RunRecord | None:
            found = None
            for run in tx.runs.list_runs():
                if run.request_id != request_id:
                    continue
                session = _readable_session(tx, context, run.session_id)
                if session is None:
                    continue
                if found is not None:
                    return None
                found = RunRecord(session.agent_id, session.version, run)
            return found

        return self._read(context, AuditAction.RUN_LOOKUP, request_id, lookup, lambda tx, run: run)

    def list_usage(self, run_id: str, context: CallContext) -> tuple[UsageRecord, ...]:
        return self._read(
            context,
            AuditAction.RUN_HISTORY,
            run_id,
            lambda tx: _readable_run(tx, context, run_id),
            lambda tx, run: tx.runs.list_usage(run.run_id),
        )

    def list_events(
        self, run_id: str, context: CallContext, *, after_sequence: int = 0, limit: int = 50
    ) -> tuple[RunEvent, ...]:
        """只读已提交的事件，不等待后续片段。"""
        _validate_page(after_sequence, limit)

        return self._read(
            context,
            AuditAction.RUN_HISTORY,
            run_id,
            lambda tx: _readable_run(tx, context, run_id),
            lambda tx, run: tx.runs.event_page(run.run_id, after_sequence, limit),
        )

    def _read[Target, T](
        self,
        context: CallContext,
        action: AuditAction,
        target: str,
        authorize: Callable[[Transaction], Target | None],
        read: Callable[[Transaction, Target], T],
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
                session_id=identifier
                if action in (AuditAction.SESSION_MESSAGES, AuditAction.SESSION_RUNS)
                else None,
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
                permitted = identifier is not None and authorize(tx) is not None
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
                authorized = authorize(tx)
                if authorized is None:
                    raise SubmissionDenied("历史读取权限已失效")
                page = read(tx, authorized)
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
