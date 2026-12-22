from dataclasses import dataclass

from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.storage import Storage

_PAGE_SIZE = 20


@dataclass(frozen=True, slots=True)
class AuditRecords:
    records: tuple[AuditEvent, ...]
    next_before: str | None


class AuditQueryService:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def query(
        self, context: CallContext, *, request_id: str | None = None, before: str | None = None
    ) -> AuditRecords:
        records = self._storage.query_audit(context, request_id=request_id)
        # 查询本身也会新增审计，按末条记录定位，避免翻页时重复或漏读。
        end = len(records)
        if before is not None:
            for index in range(end - 1, -1, -1):
                if records[index].audit_id == before:
                    end = index
                    break
            else:
                raise LookupError("审计分页位置不可用")
        start = max(0, end - _PAGE_SIZE)
        page = records[start:end][::-1]
        return AuditRecords(page, page[-1].audit_id if start else None)
