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
from agent_foundry.framework.authorization import AgentAction, CallContext, GrantKey
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.interfaces.submission import Run, RunEvent, RunView, SubmissionDenied


class RunInterrupted(RuntimeError):
    """执行未提交终态，可按执行 ID 核对最后提交的状态。"""


class RunDenied(PermissionError):
    pass


@dataclass(frozen=True, slots=True)
class RunAccess:
    storage: Storage
    context: CallContext
    run_id: str
    action: AuditAction

    def _permitted(self, tx: Transaction) -> Run | None:
        run = next((r for r in tx.runs.list_runs() if r.run_id == self.run_id), None)
        if run is None:
            return None
        session = next(s for s in tx.sessions.list_sessions() if s.session_id == run.session_id)
        if (
            self.context.principal_kind is not session.principal_kind
            or self.context.principal_id != session.principal_id
            or self.context.scope != session.scope
        ):
            return None
        key = GrantKey(
            session.principal_kind, session.principal_id, session.scope, session.agent_id
        )
        grant = tx.grants.get_grant(key)
        if grant is None or AgentAction.DEBUG not in grant.actions:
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

    def read_event(self, sequence: int, *, opening: bool) -> tuple[RunEvent | None, bool]:
        try:
            with self.storage.transaction() as tx:
                run = self.recheck(tx)
                event = tx.runs.get_event(self.run_id, sequence)
                if opening:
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
            return event, run.ended_at is not None
        except (RunDenied, SubmissionDenied):
            self.failure(AuditReason.PERMISSION_DENIED)
            raise
        except Exception:
            self.failure(AuditReason.STORAGE_FAILURE)
            raise

    def read(self) -> RunView:
        try:
            with self.storage.transaction() as tx:
                run = self.recheck(tx)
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
        except (RunDenied, SubmissionDenied):
            self.failure(AuditReason.PERMISSION_DENIED)
            raise
        except Exception:
            self.failure(AuditReason.STORAGE_FAILURE)
            raise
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
