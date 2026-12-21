from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock

from agent_foundry.framework.audit import AuditDecision, AuditEvent, AuditResult
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.storage import AuditStore, Transaction


class _PendingAudit:
    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}
        self._closed = False

    def append(self, event: AuditEvent) -> None:
        if self._closed:
            raise RuntimeError("审计事务已结束")
        if event.audit_id in self._events:
            raise ValueError("审计 ID 重复")
        self._events[event.audit_id] = event


@dataclass(frozen=True, slots=True)
class _Transaction:
    audit: AuditStore


class MemoryStorage:
    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}
        self._lock = Lock()

    @property
    def persistent_audit(self) -> bool:
        return False

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        pending = _PendingAudit()
        try:
            yield _Transaction(pending)
            with self._lock:
                if not self._events.keys().isdisjoint(pending._events):
                    raise ValueError("审计 ID 重复")
                self._events.update(pending._events)
        finally:
            pending._closed = True

    def query_audit(
        self, context: CallContext, *, request_id: str | None = None
    ) -> tuple[AuditEvent, ...]:
        decision = AuditEvent.query_decision(context)
        with self.transaction() as tx:
            tx.audit.append(decision)
        if decision.decision != AuditDecision.ALLOW:
            raise PermissionError("缺少审计查询权限")
        with self._lock:
            records = tuple(
                event
                for event in self._events.values()
                if event.scope == context.scope
                and event.audit_id != decision.audit_id
                and (request_id is None or event.request_id == request_id)
            )
        with self.transaction() as tx:
            tx.audit.append(
                AuditEvent(
                    context,
                    action=decision.action,
                    target_id=decision.target_id,
                    result=AuditResult.SUCCESS,
                )
            )
        return records
