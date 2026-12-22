import re
from dataclasses import replace
from uuid import uuid4

from agent_foundry.framework.interfaces.runtime import (
    ModelCallResult,
    ResponseEvidence,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.framework.interfaces.usage import TURN_RECORD_ID, UsageRecord
from agent_foundry.framework.sessions import redact


def _identifier(value: str | None) -> str | None:
    # 供应商返回的模型名也可能夹带错误正文或凭据。
    if not value or not re.fullmatch(r"[A-Za-z0-9_.:@+-]+(?:/[A-Za-z0-9_.:@+-]+)*", value):
        return None
    return value if redact(value) == value else None


def model_record(run_id: str, call: ModelCallResult) -> UsageRecord:
    confirmed = call.evidence == ResponseEvidence.PROVIDER_RESPONSE
    source = UsageSource.PROVIDER if confirmed else UsageSource.RUNTIME
    usage = call.usage
    if usage and usage.cost and not _identifier(usage.cost.currency):
        usage = replace(usage, cost=None)
    if call.granularity == UsageGranularity.TURN:
        record_id = TURN_RECORD_ID
    else:
        record_id = call.source_record_id or uuid4()
    return UsageRecord(
        run_id,
        usage.source if usage else source,
        record_id,
        _identifier(call.provider),
        _identifier(call.model) if confirmed else None,
        usage,
        evidence=call.evidence,
        granularity=call.granularity,
    )
