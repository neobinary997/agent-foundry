from dataclasses import dataclass, field
from uuid import UUID, uuid4

from .runtime import ModelUsage, ResponseEvidence, UsageGranularity, UsageSource

TURN_RECORD_ID = UUID(int=0)


@dataclass(frozen=True, slots=True)
class UsageRecord:
    run_id: str
    source: UsageSource
    source_record_id: UUID
    provider: str | None
    model: str | None
    usage: ModelUsage | None
    usage_id: UUID = field(default_factory=uuid4, compare=False)
    evidence: ResponseEvidence = ResponseEvidence.UNKNOWN
    granularity: UsageGranularity = field(kw_only=True, default=UsageGranularity.CALL)

    def __post_init__(self) -> None:
        if self.usage is not None:
            if self.source != self.usage.source:
                raise ValueError("用量来源不一致")
            object.__setattr__(self, "granularity", self.usage.granularity)
        if self.granularity == UsageGranularity.TURN and self.source_record_id != TURN_RECORD_ID:
            raise ValueError("整轮用量须使用固定汇总标识")

    def should_append_to(self, records: tuple["UsageRecord", ...]) -> bool:
        for existing in records:
            if (existing.source, existing.source_record_id) == (self.source, self.source_record_id):
                if existing != self:
                    raise ValueError("用量来源记录冲突")
                return False
            if (
                existing.granularity != self.granularity
                or self.granularity == UsageGranularity.TURN
            ):
                raise ValueError("整轮与逐次用量不可重复入账")
        return True
