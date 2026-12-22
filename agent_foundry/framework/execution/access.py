from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
    record_audit,
)
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.authorization.service import has_agent_action
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.interfaces.submission import Run, RunEvent, RunView, SubmissionDenied


class RunInterrupted(RuntimeError):
    """执行未提交终态，可按执行 ID 核对最后提交的状态。"""


class RunDenied(PermissionError):
    pass


@dataclass(slots=True)
class RunAccess:
    storage: Storage
    context: CallContext
    run_id: str
    action: AuditAction
    _required: AgentAction | None = field(init=False, default=None)

    def _permitted(self, tx: Transaction) -> Run | None:
        run = next((r for r in tx.runs.list_runs() if r.run_id == self.run_id), None)
        if run is None:
            return None
        session = tx.sessions.get_session(run.session_id)
        if session is None or not session.allows_actor(self.context):
            return None
        # 等待和订阅可能跨过终态。只固定本次访问所需的动作，每次交付仍复核当前授权。
        if self._required is None:
            self._required = (
                AgentAction.READ_OWN_HISTORY
                if run.ended_at is not None
                and self.action not in (AuditAction.RUN_EXECUTE, AuditAction.RUN_CANCEL)
                else AgentAction.DEBUG
            )
        if not has_agent_action(tx.grants, self.context, session.agent_id, self._required):
            return None
        if self.action == AuditAction.RUN_EXECUTE:
            agent = tx.agents.get_agent(session.agent_id)
            if agent is None or not agent.enabled:
                return None
        return run

    def _audit(
        self,
        *,
        decision: AuditDecision | None = None,
        result: AuditResult | None = None,
        reason: AuditReason | None = None,
    ) -> None:
        target = self.run_id if valid_identifier(self.run_id) else None
        record_audit(
            self.storage.transaction,
            AuditEvent(
                self.context,
                self.action,
                target or "runs",
                decision=decision,
                result=result,
                reason_code=reason,
                run_id=target,
            ),
        )

    def failure(self, reason: AuditReason) -> None:
        self._audit(result=AuditResult.FAILURE, reason=reason)

    def authorize(self) -> None:
        try:
            with self.storage.transaction() as tx:
                allowed = self._permitted(tx) is not None
            self._audit(
                decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                reason=None if allowed else AuditReason.PERMISSION_DENIED,
            )
        except Exception:
            if self.action != AuditAction.RUN_EXECUTE:
                self.failure(AuditReason.STORAGE_FAILURE)
            raise
        if not allowed:
            raise RunDenied("无权访问执行")

    def recheck(self, tx: Transaction) -> Run:
        run = self._permitted(tx)
        if run is None:
            raise RunDenied("执行访问权限已失效")
        return run

    @contextmanager
    def _operation(self, *, audit_success: bool = True) -> Iterator[tuple[Transaction, Run]]:
        try:
            with self.storage.transaction() as tx:
                run = self.recheck(tx)
                yield tx, run
                if audit_success:
                    self._record_success(tx, run)
        except (RunDenied, SubmissionDenied):
            self.failure(AuditReason.PERMISSION_DENIED)
            raise
        except Exception:
            self.failure(AuditReason.STORAGE_FAILURE)
            raise

    def _record_success(self, tx: Transaction, run: Run) -> None:
        append_audit(
            tx,
            AuditEvent(
                self.context,
                self.action,
                self.run_id,
                result=AuditResult.SUCCESS,
                run_id=self.run_id,
                session_id=run.session_id,
            ),
        )

    def cancel(self) -> bool:
        with self._operation(audit_success=False) as (tx, run):
            if run.ended_at is None:
                tx.runs.finish_run(self.run_id, datetime.now(UTC), error_code=AuditReason.CANCELLED)
                if run.started_at is None:
                    tx.sessions.release_session(
                        run.session_id, self.run_id, reply=None, mapping=None
                    )
                self._record_success(tx, run)
                return True
        self.failure(AuditReason.CONFLICT)
        return False

    def read_event(self, sequence: int, *, opening: bool) -> tuple[RunEvent | None, bool]:
        with self._operation(audit_success=opening) as (tx, run):
            return tx.runs.get_event(self.run_id, sequence), run.ended_at is not None

    def read(self) -> RunView:
        with self._operation() as (tx, run):
            if self.action == AuditAction.RUN_WAIT and run.ended_at is None:
                raise RunInterrupted("执行中断，请核对已提交状态")
            reply = next(
                (
                    m.body
                    for m in tx.sessions.list_messages()
                    if m.run_id == self.run_id and m.role == "assistant"
                ),
                None,
            )
        return RunView(
            run.run_id,
            run.session_id,
            run.request_id,
            run.queued_at,
            run.engine,
            run.model,
            run.started_at,
            run.ended_at,
            run.error_code,
            reply,
        )
