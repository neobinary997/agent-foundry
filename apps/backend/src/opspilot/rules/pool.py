from pydantic import BaseModel, ConfigDict, PositiveFloat

from opspilot.evidence.observations import ToolEvidence


class PoolThresholds(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    # #1: normal mean <=0.11 ms, contended >=266.45 ms. Peaks sampled every
    # ~300 ms cannot establish duration; require two measured intervals.
    wait_ms: PositiveFloat = 600
    acquire_ms: PositiveFloat = 250


DEFAULT_THRESHOLDS = PoolThresholds()


class PoolFinding(BaseModel):
    confirmed: bool
    summary: str
    evidence_refs: tuple[str, ...]
    gaps: tuple[str, ...]


def assess_pool(
    diagnosis_id: str, evidence: list[ToolEvidence], thresholds: PoolThresholds = DEFAULT_THRESHOLDS
) -> PoolFinding:
    if any(item.diagnosis_id != diagnosis_id for item in evidence):
        raise ValueError("evidence outside diagnosis")
    refs = []
    single_timeout = False
    for item in evidence:
        if item.phase != "incident" or item.status != "success":
            continue
        if item.source == "search_logs":
            samples = item.values.get("samples")
            if isinstance(samples, list):
                for event in samples:
                    if (
                        isinstance(event, dict)
                        and event.get("event") == "pool"
                        and event.get("timeout") is True
                        and event.get("request_id")
                    ):
                        refs.append(item.evidence_id)
                        break
        if item.source != "inspect_pool":
            continue
        values = item.values
        count = values.get("timeouts")
        waiting = values.get("pending")
        duration = values.get("wait_ms")
        acquire = values.get("acquire")
        mean = acquire.get("mean_ms") if isinstance(acquire, dict) else None
        sustained = (
            isinstance(waiting, (float, int))
            and waiting > 0
            and isinstance(duration, (float, int))
            and thresholds.wait_ms
            <= duration
            <= (item.window.end - item.window.start).total_seconds() * 1000
            and isinstance(mean, (float, int))
            and mean >= thresholds.acquire_ms
        )
        if sustained or (isinstance(count, (float, int)) and count >= 2):
            return PoolFinding(
                confirmed=True,
                summary="连接获取受阻，上游原因未核实",
                evidence_refs=(item.evidence_id,),
                gaps=("核对同窗慢查询摘要和连接占用时间",),
            )
        if count == 1:
            single_timeout = True
            refs.append(item.evidence_id)
    return PoolFinding(
        confirmed=False,
        summary="单个请求发生连接获取超时，不能解释整体延迟"
        if single_timeout
        else "观察到请求发生连接获取超时，不能解释整体延迟"
        if refs
        else "连接获取受阻证据不足",
        evidence_refs=tuple(refs),
        gaps=("核对连接等待时长、获取耗时和超时记录",),
    )
