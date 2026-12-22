import asyncio
import logging
from collections import deque
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Condition
from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
)
from agent_foundry.framework.authorization import CallContext, GrantKey
from agent_foundry.framework.interfaces.agents import DraftBinding
from agent_foundry.framework.interfaces.resources import ProviderConfig
from agent_foundry.framework.interfaces.runtime import Request, Runtime
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.interfaces.submission import (
    Message,
    RecoveryMapping,
    Run,
    RunEvent,
    RunView,
    Session,
)
from agent_foundry.framework.sessions import redact

from .access import RunAccess
from .access import RunInterrupted as RunInterrupted
from .lifecycle import Turn


@dataclass(frozen=True, slots=True)
class RunHandle:
    id: str
    session_id: str


@dataclass(frozen=True, slots=True)
class Environment:
    owner: GrantKey
    session_id: str
    workdir: Path


@dataclass(frozen=True, slots=True, repr=False)
class ResolvedDraft[T: DraftBinding]:
    binding: T
    runtime: Runtime
    instructions: str
    provider: ProviderConfig


@dataclass(slots=True, repr=False)
class _Pending:
    environment: Environment
    runtime: Runtime
    request: Request
    cleanup: Callable[[], None]
    terminal: Future[None]
    access: RunAccess
    changed: Future[None] = field(default_factory=Future)
    dispatched: bool = False

    def cancel_on_shutdown(self) -> None:
        # 关闭由宿主发起，不依赖员工此时是否仍有调试权。
        with self.access.storage.transaction() as tx:
            run = tx.runs.get_run(self.request.run_id)
            if run is None:
                raise LookupError("执行不存在")
            if run.ended_at is not None:
                return
            tx.runs.finish_run(run.run_id, datetime.now(UTC), error_code=AuditReason.CANCELLED)
            tx.sessions.release_session(run.session_id, run.run_id, reply=None, mapping=None)
        self.access.failure(AuditReason.CANCELLED)


class QueueClosed(RuntimeError):
    pass


class PendingRuns:
    """只在进程内持有排队所需的请求，事务失败立即释放工作目录。"""

    def __init__(
        self,
        capacity: int = 64,
        retain_messages: bool = False,
        max_concurrency: int = 1,
        retain_native_history: bool = False,
        queue_timeout: float = 60.0,
        run_timeout: float = 300.0,
    ) -> None:
        if type(capacity) is not int or capacity < 1:
            raise ValueError("排队容量须为正整数")
        if type(retain_messages) is not bool or type(retain_native_history) is not bool:
            raise ValueError("留存策略须为布尔值")
        if type(max_concurrency) is not int or max_concurrency < 1:
            raise ValueError("并发名额须为正整数")
        if type(queue_timeout) not in (int, float) or not 0 < queue_timeout < float("inf"):
            raise ValueError("排队超时须为有限正数，单位为秒")
        if type(run_timeout) not in (int, float) or not 0 < run_timeout < float("inf"):
            raise ValueError("运行超时须为有限正数，单位为秒")
        self._run_timeout = run_timeout
        self._available = max_concurrency
        self._queue_timeout = queue_timeout
        self._queued: deque[Future[None]] = deque()
        # 提交后到调度前，空闲运行名额对应的执行也仍是 PENDING。
        self._capacity = capacity + max_concurrency
        self._retain_messages = retain_messages
        self._retain_native_history = retain_native_history
        self._items: dict[str, _Pending] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._lock = Condition()
        self._submitting: dict[str, Future[None]] = {}
        self._closed = False
        self._on_drained: Callable[[], None] | None = None
        self._shutdown: Future[None] = Future()
        self._shutdown_errors: list[Exception] = []
        self._readers = 0

    def close(self, on_drained: Callable[[], None] | None = None) -> Future[None]:
        with self._lock:
            if self._on_drained is not None or self._shutdown.running() or self._shutdown.done():
                return self._shutdown
            self._on_drained = on_drained
            self._closed = True
            self._lock.wait_for(lambda: not self._submitting)
            for run_id, task in self._tasks.items():
                item = self._items[run_id]
                if not item.dispatched:
                    # 还未交给事件循环的工作目录可同步释放。
                    self._cleanup_on_shutdown(item.cleanup)
                if not task.done() and not item.terminal.done():
                    task.get_loop().call_soon_threadsafe(task.cancel)
        self._finish_close()
        return self._shutdown

    def _cleanup_on_shutdown(self, cleanup: Callable[[], None]) -> None:
        try:
            cleanup()
        except Exception as error:
            logging.getLogger(__name__).error("关闭时清理失败 error=%s", type(error).__name__)
            with self._lock:
                self._shutdown_errors.append(error)

    def _finish_close(self) -> None:
        with self._lock:
            if self._tasks or self._submitting or self._readers or self._on_drained is None:
                return
            if not self._shutdown.set_running_or_notify_cancel():
                return
            finish, self._on_drained = self._on_drained, None
        # 提交检查可能先持有存储锁再获取队列锁，关闭存储时不能反向持锁。
        self._cleanup_on_shutdown(finish)
        if len(self._shutdown_errors) == 1:
            self._shutdown.set_exception(self._shutdown_errors[0])
        elif self._shutdown_errors:
            self._shutdown.set_exception(ExceptionGroup("关闭时清理失败", self._shutdown_errors))
        else:
            self._shutdown.set_result(None)

    @contextmanager
    def slot(self) -> Iterator[Future[None]]:
        # 应用可被多个事件循环共用，每个名额的移交不能依赖某个特定循环。
        permit: Future[None] = Future()
        with self._lock:
            self._check_open()
            if self._available:
                self._available -= 1
                permit.set_result(None)
            else:
                self._queued.append(permit)
        try:
            yield permit
        finally:
            with self._lock:
                if not permit.done():
                    self._queued.remove(permit)
                elif self._queued:
                    self._queued.popleft().set_result(None)
                else:
                    self._available += 1

    def _check_open(self) -> None:
        if self._closed:
            raise QueueClosed("提交队列已关闭")

    @property
    def can_deliver_reply(self) -> bool:
        return self._retain_messages

    def check_capacity(self, tx: Transaction) -> None:
        with self._lock:
            self._check_open()
        tx.runs.check_capacity(self._capacity)

    @contextmanager
    def _submitting_turn(self, run_id: str) -> Iterator[Future[None]]:
        # 关闭时等待在途提交完成移交，存储事务之间仍可并发。
        with self._lock:
            self._check_open()
            terminal: Future[None] = Future()
            self._submitting[run_id] = terminal
        try:
            yield terminal
        finally:
            with self._lock:
                del self._submitting[run_id]
                self._lock.notify_all()

    def submit[T: DraftBinding](
        self,
        storage: Storage,
        owner: GrantKey,
        context: CallContext,
        prepared: str,
        runtime: Runtime,
        resolve: Callable[[Transaction], ResolvedDraft[T]],
        verify: Callable[[str, str], str],
        mapping: RecoveryMapping | None,
    ) -> RunHandle:
        retained = redact(prepared) if self._retain_messages else None
        handle = RunHandle(uuid4().hex, uuid4().hex if mapping is None else mapping.session_id)
        with self._submitting_turn(handle.id) as terminal, ExitStack() as cleanup:
            directory = TemporaryDirectory(prefix="agent-foundry-")
            cleanup.callback(directory.cleanup)
            environment = Environment(owner, handle.session_id, Path(directory.name))
            with storage.transaction() as tx:
                resolved = resolve(tx)
                binding = resolved.binding
                request = Request(
                    context.request_id,
                    handle.id,
                    handle.session_id,
                    prepared,
                    resolved.instructions,
                    str(binding.version),
                    binding.application_revision,
                    str(binding.provider_revision),
                    binding.configuration_fingerprint,
                    environment.workdir,
                    resolved.provider,
                    retain_native_history=self._retain_native_history,
                    native_session_id=None if mapping is None else mapping.native_session_id,
                )
                deadline = asyncio.get_running_loop().time() + self._queue_timeout
                self._write(
                    tx, binding, context, handle, retained, resolved.provider.model, mapping
                )
            with self._lock:
                if terminal.done():
                    return handle
                access = RunAccess(storage, context, handle.id, AuditAction.RUN_EXECUTE)
                item = _Pending(
                    environment, runtime, request, cleanup.pop_all().close, terminal, access
                )
                self._items[handle.id] = item
                task = asyncio.create_task(self._run(item, verify, deadline))
                self._tasks[handle.id] = task
                task.add_done_callback(lambda finished: self._release(handle.id, finished))
        return handle

    def _release(self, run_id: str, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and task.exception() is not None:
            logging.getLogger(__name__).error("执行中断 run_id=%s", run_id)
        with self._lock:
            item = self._items[run_id]
        try:
            if self._closed:
                self._cleanup_on_shutdown(item.cleanup)
                if not item.terminal.done():
                    self._cleanup_on_shutdown(item.cancel_on_shutdown)
            else:
                item.cleanup()
        finally:
            with self._lock:
                del self._tasks[run_id]
                del self._items[run_id]
                item.changed.set_result(None)
                if not item.terminal.done():
                    item.terminal.set_result(None)
            self._finish_close()

    async def _run(
        self,
        item: _Pending,
        verify: Callable[[str, str], str],
        deadline: float,
    ) -> None:
        with ExitStack() as stack:
            with self._lock:
                if self._closed:
                    return
                item.dispatched = True
                permit = stack.enter_context(self.slot())
            loop = asyncio.get_running_loop()
            if not permit.done():
                # 等待超时不能取消共享名额，否则归还时会误增并发上限。
                await asyncio.wait({asyncio.wrap_future(permit)}, timeout=deadline - loop.time())
            if self._closed:
                return
            turn = Turn(
                access=item.access,
                runtime=item.runtime,
                request=item.request,
                verify=verify,
                retain_messages=self._retain_messages,
                notify=lambda: self._notify(item.request.run_id),
                stopped=item.terminal.done,
                closing=lambda: self._closed,
                cleanup=lambda: (
                    self._cleanup_on_shutdown(item.cleanup) if self._closed else item.cleanup()
                ),
                timed_out=lambda: self._notify(item.request.run_id, stopped=True),
            )
            await turn.execute(
                run_timeout=self._run_timeout,
                queue_expired=not permit.done() or loop.time() >= deadline,
            )

    def _notify(self, run_id: str, *, stopped: bool = False) -> None:
        with self._lock:
            item = self._items.get(run_id)
            if item is not None:
                if stopped:
                    item.terminal.set_result(None)
                changed, item.changed = item.changed, Future()
                changed.set_result(None)

    @contextmanager
    def reading(self) -> Iterator[None]:
        """等待结果及交付审计结束后才允许关闭存储。"""
        # 通知只唤醒等待者，实际读取终态和写入访问审计仍需要存储。
        with self._lock:
            if self._shutdown.running() or self._shutdown.done():
                raise RunInterrupted("应用已关闭")
            self._readers += 1
        try:
            yield
        finally:
            with self._lock:
                self._readers -= 1
            self._finish_close()

    async def events(
        self, storage: Storage, run_id: str, context: CallContext, after_sequence: int
    ) -> AsyncIterator[RunEvent]:
        if type(after_sequence) is not int or after_sequence < 0:
            raise ValueError("事件游标须为非负整数")
        access = RunAccess(storage, context, run_id, AuditAction.RUN_EVENTS)
        opening = True
        while True:
            # 不跨 yield 持有读取资格，调用方停止拉取不能阻碍应用关闭。
            with self.reading():
                if opening:
                    access.authorize()
                while True:
                    # 先获取通知再查已提交事件，防止在补读和等待之间漏掉一次提交。
                    with self._lock:
                        item = self._items.get(run_id)
                        changed = item.changed if item is not None else None
                    event, ended = access.read_event(after_sequence + 1, opening=opening)
                    opening = False
                    if event is not None:
                        break
                    if ended:
                        return
                    if changed is None:
                        raise RunInterrupted("执行中断，请核对已提交的事件")
                    await asyncio.shield(asyncio.wrap_future(changed))
            yield event
            if event.kind in ("COMPLETED", "FAILED", "CANCELLED", "TIMEOUT"):
                return
            after_sequence = event.sequence

    async def cancel(self, storage: Storage, run_id: str, context: CallContext) -> bool:
        access = RunAccess(storage, context, run_id, AuditAction.RUN_CANCEL)
        access.authorize()
        with self._lock:
            task = self._tasks.get(run_id)
            # 其他线程可在 PENDING 已提交、调度任务尚未登记时拿到执行 ID。
            if task is None and run_id in self._submitting:
                if not access.cancel():
                    return False
                self._submitting[run_id].set_result(None)
                return True
        # 与启动、终态提交在同一事件循环串行处理，避免跨线程直接操作 Task。
        if task is not None and task.get_loop() is not asyncio.get_running_loop():
            result = asyncio.run_coroutine_threadsafe(self._cancel(access, task), task.get_loop())
            return await asyncio.wrap_future(result)
        return await self._cancel(access, task)

    async def _cancel(self, access: RunAccess, task: asyncio.Task[None] | None) -> bool:
        if not access.cancel():
            return False
        if task is not None:
            task.cancel()
        self._notify(access.run_id, stopped=True)
        return True

    def get_run(self, storage: Storage, run_id: str, context: CallContext) -> RunView:
        access = RunAccess(storage, context, run_id, AuditAction.RUN_GET)
        access.authorize()
        return access.read()

    async def wait(self, storage: Storage, run_id: str, context: CallContext) -> RunView:
        with self.reading():
            access = RunAccess(storage, context, run_id, AuditAction.RUN_WAIT)
            access.authorize()
            with self._lock:
                item = self._items.get(run_id)
                terminal = item.terminal if item is not None else self._submitting.get(run_id)
            if terminal is not None:
                await asyncio.shield(asyncio.wrap_future(terminal))
            return access.read()

    def _write(
        self,
        tx: Transaction,
        binding: DraftBinding,
        context: CallContext,
        handle: RunHandle,
        retained: str | None,
        model: str,
        mapping: RecoveryMapping | None,
    ) -> None:
        now = datetime.now(UTC)
        if mapping is not None:
            tx.sessions.claim_session(mapping, handle.id)
        else:
            tx.sessions.insert_session(
                Session(
                    handle.session_id,
                    context.principal_kind,
                    context.principal_id,
                    context.scope,
                    binding.agent_id,
                    binding.version,
                    binding.application_revision,
                    binding.configuration_fingerprint,
                    handle.id,
                    now,
                )
            )
        tx.runs.insert_run(
            Run(handle.id, handle.session_id, context.request_id, now, binding.engine, model),
            self._capacity,
            context,
        )
        tx.runs.append_event(RunEvent(handle.id, 1, now))
        if retained is not None:
            sequence = 1 + sum(
                m.session_id == handle.session_id for m in tx.sessions.list_messages()
            )
            tx.sessions.append_message(
                Message(uuid4().hex, handle.session_id, handle.id, sequence, retained, now)
            )
        append_audit(
            tx,
            AuditEvent(
                context,
                AuditAction.RUN_SUBMIT,
                binding.agent_id,
                result=AuditResult.SUCCESS,
                run_id=handle.id,
                session_id=handle.session_id,
            ),
        )
