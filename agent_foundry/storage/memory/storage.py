from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

from agent_foundry.framework.audit import AuditedStorage, AuditEvent
from agent_foundry.framework.interfaces.resources import ProviderRevision, ResourceStore
from agent_foundry.framework.interfaces.storage import AuditStore, Transaction

type _History = dict[str, tuple[ProviderRevision, ...]]


class _Transaction:
    def __init__(self, snapshot: _History) -> None:
        self._snapshot = snapshot
        self._updates: _History = {}
        self._events: dict[str, AuditEvent] = {}
        self._closed = False

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("事务已结束")

    @property
    def audit(self) -> AuditStore:
        return self

    @property
    def resources(self) -> ResourceStore:
        return self

    def append(self, event: AuditEvent) -> None:
        self._check_open()
        if event.audit_id in self._events:
            raise ValueError("审计 ID 重复")
        self._events[event.audit_id] = event

    def _versions(self, resource_id: str) -> tuple[ProviderRevision, ...]:
        self._check_open()
        return self._updates.get(resource_id, self._snapshot.get(resource_id, ()))

    def get_provider(self, scope: str, resource_id: str, revision: int) -> ProviderRevision | None:
        versions = self._versions(resource_id)
        if 1 <= revision <= len(versions) and versions[0].scope == scope:
            return versions[revision - 1]
        return None

    def latest_provider(self, scope: str, resource_id: str) -> ProviderRevision | None:
        versions = self._versions(resource_id)
        return versions[-1] if versions and versions[0].scope == scope else None

    def append_provider(self, provider: ProviderRevision) -> None:
        versions = self._versions(provider.resource_id)
        if versions and versions[0].scope != provider.scope:
            raise PermissionError("资源不属于当前范围")
        if provider.revision != len(versions) + 1:
            raise ValueError("资源修订不连续")
        self._updates[provider.resource_id] = (*versions, provider)


class MemoryStorage(AuditedStorage):
    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}
        self._providers: _History = {}
        self._lock = Lock()
        self._closed = False

    @property
    def persistent_audit(self) -> bool:
        return False

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._providers = {}
            self._events.clear()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("内存存储已关闭")

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            self._check_open()
            tx = _Transaction(self._providers)
        try:
            yield tx
            with self._lock:
                self._check_open()
                if not self._events.keys().isdisjoint(tx._events):
                    raise ValueError("审计 ID 重复")
                # 快照只读，同一资源被并发修改时整笔回滚，避免覆盖已提交修订。
                for key in tx._updates:
                    if self._providers.get(key) is not tx._snapshot.get(key):
                        raise RuntimeError("资源已被并发修改")
                if tx._updates:
                    self._providers = self._providers | tx._updates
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
