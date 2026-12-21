from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

from agent_foundry.framework.audit import AuditedStorage, AuditEvent
from agent_foundry.framework.interfaces.storage import AuditStore, Transaction


class _Transaction:
    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}
        self._closed = False

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("事务已结束")

    @property
    def audit(self) -> AuditStore:
        return self

    def append(self, event: AuditEvent) -> None:
        self._check_open()
        if event.audit_id in self._events:
            raise ValueError("审计 ID 重复")
        self._events[event.audit_id] = event


class MemoryStorage(AuditedStorage):
    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}
        self._lock = Lock()
        self._closed = False

    @property
    def persistent_audit(self) -> bool:
        return False

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._events.clear()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("内存存储已关闭")

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            self._check_open()
            tx = _Transaction()
        try:
            yield tx
            with self._lock:
                self._check_open()
                if not self._events.keys().isdisjoint(tx._events):
                    raise ValueError("审计 ID 重复")
                self._events.update(tx._events)
        finally:
            tx._closed = True

    def _read_audit(
        self, scope: str, request_id: str | None, exclude_audit_id: str
    ) -> tuple[AuditEvent, ...]:
        with self._lock:
            self._check_open()
            return tuple(
                event
                for event in self._events.values()
                if event.scope == scope
                and event.audit_id != exclude_audit_id
                and (request_id is None or event.request_id == request_id)
            )
