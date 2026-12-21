from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from agent_foundry.framework.audit import (
    AuditAction,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
)
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.agents import DEFAULT_APPLICATION_REVISION
from agent_foundry.framework.interfaces.runtime import Event, Request, Runtime
from agent_foundry.framework.interfaces.storage import Storage
from agent_foundry.framework.interfaces.submission import RecoveryMapping
from agent_foundry.framework.sessions import StreamRedactor, redact

from .access import RunAccess, RunDenied


@dataclass(frozen=True, slots=True)
class _Outcome:
    failure: AuditReason | None = None
    reply: str | None = None
    mapping: RecoveryMapping | None = None


class _FragmentWriteFailed(RuntimeError):
    pass


async def _invoke(
    access: RunAccess,
    runtime: Runtime,
    request: Request,
    verify: Callable[[str, str], str],
    retain_messages: bool,
    notify: Callable[[], None],
) -> _Outcome:
    try:
        access.authorize()
        with access.storage.transaction() as tx:
            run = access.recheck(tx)
    except RunDenied:
        return _Outcome(AuditReason.PERMISSION_DENIED)
    except Exception:
        return _Outcome(AuditReason.STORAGE_FAILURE)

    # 自定义应用只核验最终回复，不能把未经核验的片段作为正文交付。
    stream_text = retain_messages and request.application_revision == DEFAULT_APPLICATION_REVISION
    redactor = StreamRedactor()

    async def emit(event: Event) -> None:
        text = redactor.fragment(event.text) if stream_text else None
        try:
            with access.storage.transaction() as tx:
                tx.runs.append_fragment(request.run_id, datetime.now(UTC), text)
        except Exception as error:
            raise _FragmentWriteFailed from error
        notify()

    try:
        result = await runtime.execute(request, emit)
        native = result.native_session_id
        mapping = None
        if (
            request.retain_native_history
            and native
            and await runtime.has_native_history(request.session_id, native)
        ):
            mapping = RecoveryMapping(request.session_id, run.engine, native, request.run_id)
    except _FragmentWriteFailed:
        return _Outcome(AuditReason.STORAGE_FAILURE)
    except Exception:
        return _Outcome(AuditReason.ENGINE_FAILURE)

    try:
        reply = verify(request.application_revision, result.reply)
        if type(reply) is not str or not reply.strip():
            raise ValueError("核验未返回最终回复")
        reply.encode()
        return _Outcome(reply=redact(reply) if retain_messages else None, mapping=mapping)
    except Exception:
        return _Outcome(AuditReason.VERIFICATION_FAILURE)


async def execute_turn(
    storage: Storage,
    runtime: Runtime,
    request: Request,
    verify: Callable[[str, str], str],
    context: CallContext,
    retain_messages: bool,
    notify: Callable[[], None],
    *,
    queue_expired: bool,
) -> None:
    access = RunAccess(storage, context, request.run_id, AuditAction.RUN_EXECUTE)
    try:
        if queue_expired:
            outcome = _Outcome(AuditReason.QUEUE_TIMEOUT)
        else:
            with storage.transaction() as tx:
                tx.runs.start_run(request.run_id, datetime.now(UTC))
                if request.native_session_id is not None:
                    tx.sessions.consume_mapping(request.session_id, request.run_id)
            notify()
            outcome = await _invoke(access, runtime, request, verify, retain_messages, notify)
        with storage.transaction() as tx:
            tx.runs.finish_run(
                request.run_id,
                datetime.now(UTC),
                error_code=outcome.failure,
            )
            tx.sessions.release_session(
                request.session_id,
                request.run_id,
                reply=outcome.reply,
                mapping=outcome.mapping,
            )
            if outcome.failure is None:
                append_audit(
                    tx,
                    AuditEvent(
                        context,
                        AuditAction.RUN_EXECUTE,
                        request.run_id,
                        result=AuditResult.SUCCESS,
                        run_id=request.run_id,
                        session_id=request.session_id,
                    ),
                )
        notify()
    except Exception:
        access.failure(AuditReason.STORAGE_FAILURE)
        return
    if outcome.failure is not None:
        access.failure(outcome.failure)
