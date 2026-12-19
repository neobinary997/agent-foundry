"""Derive verified findings from scoped observations without external I/O."""

from opspilot.config.catalog import DEFAULT_SERVICE, Service
from opspilot.evidence.models import (
    Finding,
    VerifiedEvidence,
    Window,
)
from opspilot.evidence.observations import ToolEvidence
from opspilot.rules.causes import Thresholds, analyze_causes
from opspilot.rules.pool import PoolThresholds, assess_pool
from opspilot.rules.sql import sql_findings
from opspilot.runtime import (
    IncompatibleCheckpoint,
    Task,
)


def pool_thresholds(config: Service) -> PoolThresholds:
    return PoolThresholds(wait_ms=config.wait_ms, acquire_ms=config.acquire_ms)


def evaluate(
    task: Task, items: dict[str, ToolEvidence], config: Service = DEFAULT_SERVICE
) -> tuple[Finding, ...]:
    if any(
        item.target != config.target or item.diagnosis_id != task.diagnosis_id
        for item in items.values()
    ):
        raise IncompatibleCheckpoint("foreign evidence")
    window = Window(start=task.start, end=task.end)
    evidence = [v for v in items.values() if v.phase == "incident" and v.window == window]
    pool = assess_pool(task.diagnosis_id, evidence, pool_thresholds(config))
    finding = None
    if pool.evidence_refs:
        finding = Finding(
            kind="pool_blocked" if pool.confirmed else "pool_timeout",
            conclusion=pool.summary,
            status="已确认" if pool.confirmed else "观察",
            evidence=tuple(
                VerifiedEvidence(
                    diagnosis_id=i.diagnosis_id, evidence_id=i.evidence_id, summary=i.summary
                )
                for i in evidence
                if i.evidence_id in pool.evidence_refs
            ),
            actions=("check_sql", "check_pool"),
        )
    thresholds = Thresholds(
        slow_ms=config.slow_ms, ratio=config.ratio, increase_ms=config.increase_ms
    )
    return sql_findings(task.diagnosis_id, window, items, thresholds) + analyze_causes(
        task.diagnosis_id, window, evidence, finding, thresholds=thresholds
    )
