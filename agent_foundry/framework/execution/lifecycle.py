import asyncio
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
from agent_foundry.framework.interfaces.agents import DEFAULT_APPLICATION_REVISION
from agent_foundry.framework.interfaces.runtime import Event, Request, Runtime
from agent_foundry.framework.interfaces.submission import RecoveryMapping
from agent_foundry.framework.interfaces.usage import UsageRecord
from agent_foundry.framework.sessions import StreamRedactor, redact
from agent_foundry.framework.usage import model_record

from .access import RunAccess, RunDenied


@dataclass(frozen=True, slots=True)
class _Outcome:
    failure: AuditReason | None = None
    reply: str | None = None
    mapping: RecoveryMapping | None = None
    records: tuple[UsageRecord, ...] = ()

    @property
    def model(self) -> str | None:
        models = {record.model for record in self.records}
        return next(iter(models)) if len(models) == 1 else None


class _FragmentWriteFailed(RuntimeError):
    pass


@dataclass(frozen=True, slots=True, repr=False)
class Turn:
    access: RunAccess
    runtime: Runtime
    request: Request
    verify: Callable[[str, str], str]
    retain_messages: bool
    notify: Callable[[], None]
    cleanup: Callable[[], None]
    stopped: Callable[[], bool]
    closing: Callable[[], bool]
    timed_out: Callable[[], None]

    async def execute(self, *, queue_expired: bool, run_timeout: float) -> None:
        access, request = self.access, self.request
        storage = access.storage
        try:
            if queue_expired:
                outcome = _Outcome(AuditReason.QUEUE_TIMEOUT)
            else:
                with storage.transaction() as tx:
                    tx.runs.start_run(request.run_id, datetime.now(UTC))
                    if request.native_session_id is not None:
                        tx.sessions.consume_mapping(request.session_id, request.run_id)
                self.notify()
                try:
                    outcome = await self._invoke(run_timeout)
                finally:
                    # 引擎可能忽略取消并继续产出。仅在它退出后释放已终止的会话。
                    if self.stopped():
                        self.cleanup()
                        with storage.transaction() as tx:
                            tx.sessions.release_session(
                                request.session_id, request.run_id, reply=None, mapping=None
                            )
                if self.stopped() or self.closing():
                    return
            with storage.transaction() as tx:
                for record in outcome.records:
                    tx.runs.append_usage(record)
                tx.runs.finish_run(
                    request.run_id,
                    datetime.now(UTC),
                    error_code=outcome.failure,
                    model=outcome.model,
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
                            access.context,
                            AuditAction.RUN_EXECUTE,
                            request.run_id,
                            result=AuditResult.SUCCESS,
                            run_id=request.run_id,
                            session_id=request.session_id,
                        ),
                    )
            self.notify()
        except Exception:
            access.failure(AuditReason.STORAGE_FAILURE)
            return
        if outcome.failure is not None:
            access.failure(outcome.failure)

    async def _invoke(self, run_timeout: float) -> _Outcome:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + run_timeout
        access = self.access
        try:
            access.authorize()
        except RunDenied:
            return _Outcome(AuditReason.PERMISSION_DENIED)
        except Exception:
            return _Outcome(AuditReason.STORAGE_FAILURE)

        async with asyncio.TaskGroup() as group:
            invocation = group.create_task(self._invoke_runtime(deadline))
            await asyncio.wait({invocation}, timeout=deadline - loop.time())
            if invocation.done() and loop.time() < deadline:
                return invocation.result()
            with access.storage.transaction() as tx:
                tx.runs.finish_run(
                    self.request.run_id, datetime.now(UTC), error_code=AuditReason.RUN_TIMEOUT
                )
            self.timed_out()
            invocation.cancel()
            access.failure(AuditReason.RUN_TIMEOUT)
            return _Outcome(AuditReason.RUN_TIMEOUT)

    async def _invoke_runtime(self, deadline: float) -> _Outcome:
        access, runtime, request = self.access, self.runtime, self.request

        def discard_result() -> bool:
            return self.stopped() or self.closing() or asyncio.get_running_loop().time() >= deadline

        if discard_result():
            return _Outcome(AuditReason.CANCELLED)
        try:
            with access.storage.transaction() as tx:
                run = access.recheck(tx)
        except RunDenied:
            return _Outcome(AuditReason.PERMISSION_DENIED)
        except Exception:
            return _Outcome(AuditReason.STORAGE_FAILURE)

        # 自定义应用只核验最终回复，不能把未经核验的片段作为正文交付。
        stream_text = (
            self.retain_messages and request.application_revision == DEFAULT_APPLICATION_REVISION
        )
        redactor = StreamRedactor()

        async def emit(event: Event) -> None:
            if discard_result():
                return
            text = redactor.fragment(event.text) if stream_text else None
            try:
                with access.storage.transaction() as tx:
                    tx.runs.append_fragment(request.run_id, datetime.now(UTC), text)
            except Exception as error:
                raise _FragmentWriteFailed from error
            self.notify()

        records: tuple[UsageRecord, ...] = ()
        try:
            result = await runtime.execute(request, emit)
            if discard_result():
                return _Outcome(AuditReason.CANCELLED)
            records = tuple(model_record(request.run_id, call) for call in result.model_calls)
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
            return _Outcome(AuditReason.ENGINE_FAILURE, records=records)

        if discard_result():
            return _Outcome(AuditReason.CANCELLED)
        try:
            reply = self.verify(request.application_revision, result.reply)
            if type(reply) is not str or not reply.strip():
                raise ValueError("核验未返回最终回复")
            reply.encode()
            return _Outcome(
                reply=redact(reply) if self.retain_messages else None,
                mapping=mapping,
                records=records,
            )
        except Exception:
            return _Outcome(AuditReason.VERIFICATION_FAILURE, records=records)
