import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Condition, Timer
from typing import Protocol
from uuid import UUID

from .adapters import (
    ChannelConnection,
    ChannelEndpoint,
    ChannelEvent,
    ChannelFailure,
    ChannelRegistry,
    ChannelStatus,
    ChannelUpdate,
)

_logger = logging.getLogger(__name__)


class ManagedEndpoint(ChannelEndpoint, Protocol):
    @property
    def revision(self) -> int: ...

    @property
    def credential_ref(self) -> UUID: ...


class Scheduled(Protocol):
    def cancel(self) -> None: ...


def _schedule(delay: float, run: Callable[[], None]) -> Timer:
    timer = Timer(delay, run)
    timer.daemon = True
    timer.start()
    return timer


@dataclass(frozen=True, slots=True)
class ChannelOptions:
    adapters: ChannelRegistry | None = None
    schedule: Callable[[float, Callable[[], None]], Scheduled] = _schedule
    receive: Callable[[ChannelEvent], None] | None = None


@dataclass(slots=True)
class _Attempt:
    instance: ManagedEndpoint
    status: ChannelStatus
    failure: ChannelFailure | None = None
    delay: float = 0
    task: Scheduled | None = None
    connection: ChannelConnection | None = None
    pending: deque[ChannelEvent] = field(default_factory=deque, repr=False)

    def stop(self) -> None:
        if self.task is not None:
            self.task.cancel()
        if self.connection is not None:
            try:
                self.connection.stop()
            except Exception:
                # 旧回调已失效。单个适配器报错不能中断其他实例的清理。
                _logger.error("渠道连接释放失败 instance_id=%s", self.instance.instance_id)


type EventHandler = Callable[[ChannelEvent, ChannelConnection, Callable[[], bool]], None]


class ChannelConnections:
    def __init__(
        self,
        credentials: Callable[[ManagedEndpoint], dict[str, str]],
        adapters: ChannelRegistry,
        options: ChannelOptions,
        handlers: dict[str, EventHandler],
        enabled: Callable[[ManagedEndpoint], bool],
    ) -> None:
        self._credentials = credentials
        self._adapters = adapters
        self._options = options
        self._handlers = handlers
        self._enabled = enabled
        self._attempts: dict[str, _Attempt] = {}
        self._guard = Condition()
        self._closed = False
        self._running = 0

    def state(self, instance_id: str) -> tuple[ChannelStatus, ChannelFailure | None]:
        with self._guard:
            current = self._attempts.get(instance_id)
            if current is None:
                return ChannelStatus.DISABLED, None
            return current.status, current.failure

    def apply(self, instance: ManagedEndpoint, *, reconnect: bool = False) -> None:
        key = instance.instance_id
        with self._guard:
            old = self._attempts.get(key)
            if self._closed or (old and old.instance.revision > instance.revision):
                return
            if (
                old
                and not reconnect
                and (
                    old.instance.enabled == instance.enabled
                    and old.instance.method == instance.method
                    and old.instance.credential_ref == instance.credential_ref
                )
            ):
                old.instance = instance
                return
            if not instance.enabled:
                attempt = _Attempt(instance, ChannelStatus.DISABLED)
            elif self._options.receive is None and instance.channel not in self._handlers:
                # 未装配业务处理入口时不能订阅，否则会确认并丢弃消息。
                attempt = _Attempt(instance, ChannelStatus.FAILED, ChannelFailure.CONFIGURATION)
            else:
                attempt = _Attempt(instance, ChannelStatus.CONNECTING)
            self._attempts[key] = attempt
        if old:
            old.stop()
        if attempt.status == ChannelStatus.CONNECTING:
            with self._guard:
                if self._current(attempt):
                    attempt.task = self._options.schedule(0, lambda: self._connect(attempt))

    def _current(self, attempt: _Attempt) -> bool:
        return self._attempts.get(attempt.instance.instance_id) is attempt

    def _connect(self, attempt: _Attempt) -> None:
        with self._guard:
            if not self._current(attempt):
                return
            self._running += 1
        try:
            instance = attempt.instance
            values = self._credentials(instance)
            with self._guard:
                if not self._current(attempt):
                    return
            connection = self._adapters.resolve(instance.channel).start(
                instance,
                values,
                lambda event: self._receive(attempt, event),
                lambda update: self._notify(attempt, update),
            )
            with self._guard:
                attempt.connection = connection
                current = self._current(attempt)
                pending = bool(attempt.pending)
            if not current:
                attempt.stop()
                return
        except Exception as error:
            self._notify(attempt, ChannelUpdate(ChannelStatus.FAILED, _failure(error)))
            return
        finally:
            with self._guard:
                self._running -= 1
                self._guard.notify_all()
        # 业务回调可能触发整个应用关闭，不能再被当作待关闭的握手。
        if pending:
            self._drain(attempt, connection)

    def _receive(self, attempt: _Attempt, event: ChannelEvent) -> None:
        with self._guard:
            if not self._current(attempt) or attempt.status != ChannelStatus.CONNECTED:
                return
            # 首帧可能先于握手返回。处理中的帧留在队首，后续消息必须等它建好会话。
            attempt.pending.append(event)
            connection = attempt.connection
            if connection is None or len(attempt.pending) > 1:
                return
        self._drain(attempt, connection)

    def _drain(self, attempt: _Attempt, connection: ChannelConnection) -> None:
        def active() -> bool:
            # 先读已提交配置，避免在持有连接锁时等待管理事务。
            if not self._enabled(attempt.instance):
                return False
            with self._guard:
                return self._current(attempt) and attempt.status == ChannelStatus.CONNECTED

        while True:
            with self._guard:
                if not self._current(attempt) or attempt.status != ChannelStatus.CONNECTED:
                    return
                event = attempt.pending[0]
            try:
                if self._options.receive is not None:
                    self._options.receive(event)
                else:
                    self._handlers[attempt.instance.channel](event, connection, active)
            except Exception:
                self._notify(
                    attempt, ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED)
                )
                raise
            with self._guard:
                attempt.pending.popleft()
                if not attempt.pending:
                    return

    def _notify(self, attempt: _Attempt, update: ChannelUpdate) -> None:
        with self._guard:
            if not self._current(attempt):
                return
            if update.failure is None:
                if update.status == ChannelStatus.CONNECTED:
                    attempt.delay = 0
                    attempt.failure = None
                attempt.status = update.status
                return
            # 替换后旧连接的事件、重复失败通知和迟到的握手结果全部失效。
            replacement = _Attempt(attempt.instance, ChannelStatus.FAILED, update.failure)
            self._attempts[attempt.instance.instance_id] = replacement
            if update.failure == ChannelFailure.DISCONNECTED:
                replacement.status = ChannelStatus.RECONNECTING
                replacement.delay = min(60, max(1, attempt.delay * 2))
                replacement.task = self._options.schedule(
                    replacement.delay, lambda: self._connect(replacement)
                )
        attempt.stop()

    @property
    def closed(self) -> bool:
        with self._guard:
            return self._closed

    def close(self) -> None:
        with self._guard:
            self._closed = True
            attempts = tuple(self._attempts.values())
            self._attempts.clear()
        for attempt in attempts:
            attempt.stop()
        with self._guard:
            self._guard.wait_for(lambda: self._running == 0)

    def probe(self, instance: ManagedEndpoint) -> ChannelFailure | None:
        try:
            values = self._credentials(instance)
            self._adapters.resolve(instance.channel).test_connection(instance, values)
        except Exception as error:
            return _failure(error)
        return None


def _failure(error: Exception) -> ChannelFailure:
    if isinstance(error, PermissionError):
        return ChannelFailure.AUTHENTICATION
    if isinstance(error, (LookupError, ValueError)):
        return ChannelFailure.CONFIGURATION
    return ChannelFailure.DISCONNECTED
