import logging
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING

from agent_foundry.framework.authorization import CallContext

from .events import AuditDecision, AuditEvent, AuditReason, AuditResult

if TYPE_CHECKING:
    from agent_foundry.framework.interfaces.storage import Transaction

_logger = logging.getLogger(__name__)


@contextmanager
def _audit_write(event: AuditEvent) -> Iterator[None]:
    try:
        yield
    except Exception:
        _logger.error("审计写入失败 action=%s request_id=%s", event.action, event.request_id)
        raise


def append_audit(tx: "Transaction", event: AuditEvent) -> None:
    with _audit_write(event):
        tx.audit.append(event)


def record_audit(
    transaction: Callable[[], AbstractContextManager["Transaction"]], event: AuditEvent
) -> None:
    """独立提交访问决定或失败记录。成功的业务变更仍在业务事务内追加审计。"""
    with _audit_write(event), transaction() as tx:
        tx.audit.append(event)


class AuditedStorage(ABC):
    """查询前独立提交访问决定，当前查询不能把自己的审计当作历史返回。"""

    @abstractmethod
    def transaction(self) -> AbstractContextManager["Transaction"]: ...

    @abstractmethod
    def _read_audit(
        self, scope: str, request_id: str | None, exclude_audit_id: str
    ) -> tuple[AuditEvent, ...]: ...

    def query_audit(
        self, context: CallContext, *, request_id: str | None = None
    ) -> tuple[AuditEvent, ...]:
        decision = AuditEvent.query_decision(context)
        record_audit(self.transaction, decision)
        if decision.decision != AuditDecision.ALLOW:
            raise PermissionError("缺少审计查询权限")

        result = AuditResult.FAILURE
        try:
            records = self._read_audit(context.scope, request_id, decision.audit_id)
            result = AuditResult.SUCCESS
            return records
        finally:
            record_audit(
                self.transaction,
                AuditEvent(
                    context,
                    action=decision.action,
                    target_id=decision.target_id,
                    result=result,
                    reason_code=AuditReason.STORAGE_FAILURE
                    if result == AuditResult.FAILURE
                    else None,
                ),
            )
