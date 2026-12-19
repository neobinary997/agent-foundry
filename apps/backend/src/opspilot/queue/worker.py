"""Lease-fenced Runtime execution for one claimed diagnosis."""

import asyncio
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import Protocol

from opspilot.agent.investigator import finish, investigate
from opspilot.config.catalog import DEFAULT_CATALOG, Catalog
from opspilot.evidence.models import Phase, Replay, Report, ScopedWindow, Snapshot, Window
from opspilot.infrastructure import log_event, run_sync
from opspilot.reports.render import Propose
from opspilot.runtime import CheckpointStore, IncompatibleCheckpoint, Limits, State
from opspilot.runtime.loop import Model
from opspilot.runtime.state import DEFAULT_LIMITS

from .scheduler import DiagnosisQueue, Job, Lease, LeaseLost


class WorkerStore:
    def __init__(self, queue: DiagnosisQueue, lease: Lease, limits: Limits = DEFAULT_LIMITS):
        self.limits = limits
        self.queue = queue
        self.lease = lease

    async def transact[T](self, operation: Callable[[], T]) -> T:
        return await run_sync(operation)

    async def load(self, diagnosis_id: str) -> State | None:
        if diagnosis_id != self.lease.diagnosis_id:
            raise ValueError("Wrong diagnosis")

        return await self.transact(lambda: self.queue.load_checkpoint(self.lease))

    async def save(self, state: State) -> None:
        if state.task.diagnosis_id != self.lease.diagnosis_id:
            raise ValueError("Wrong diagnosis")
        if state.stop_reason == "cancelled":
            # Process shutdown must leave the last committed step resumable.
            return

        await self.transact(lambda: self.queue.save_checkpoint(self.lease, state))


async def execute(
    queue: DiagnosisQueue, claimed: Job, callback: Callable[[WorkerStore], Awaitable[Report]]
) -> Job:
    """Run one callback while renewing its lease; a lost lease cancels in-flight work."""
    lease = claimed.owner
    if not lease or claimed.status != "running":
        raise LeaseLost(claimed.diagnosis_id)
    store = WorkerStore(queue, lease, claimed.limits)
    initial = await store.transact(lambda: queue.heartbeat(lease))
    assert initial.deadline and initial.accounted_at
    timeout = min(initial.remaining, initial.deadline - initial.accounted_at).total_seconds()

    async def renew() -> None:
        while True:
            await asyncio.sleep(queue.settings.heartbeat_seconds)
            await store.transact(lambda: queue.heartbeat(lease))

    heartbeat = asyncio.create_task(renew())
    work = asyncio.ensure_future(callback(store))
    try:
        done, _ = await asyncio.wait(
            (work, heartbeat), timeout=timeout, return_when=asyncio.FIRST_COMPLETED
        )
        if heartbeat in done:
            await heartbeat
        if work not in done:
            await store.transact(lambda: queue.get(lease.diagnosis_id))
            raise LeaseLost(lease.diagnosis_id)
        # Tool sessions wrap task failures in exception groups.
        try:
            report = work.result()
        except* LeaseLost as lost:
            raise LeaseLost(lease.diagnosis_id) from lost
        except* IncompatibleCheckpoint:
            report = None
        if report is None:
            return await store.transact(lambda: queue.reject_checkpoint(lease))
        if report.diagnosis_id != lease.diagnosis_id:
            raise ValueError("Wrong report")
        return await store.transact(lambda: queue.finish(lease, report.model_dump(mode="json")))
    finally:
        work.cancel()
        heartbeat.cancel()
        await asyncio.gather(work, heartbeat, return_exceptions=True)


def _live_source(
    pair: Replay,
    loader: Callable[[Window], Awaitable[Snapshot]],
    on_collect: Callable[[], None] | None = None,
) -> Callable[[Phase], Awaitable[Snapshot]]:
    async def source(phase: Phase) -> Snapshot:
        nonlocal on_collect
        if on_collect is not None:
            callback, on_collect = on_collect, None
            await run_sync(callback)
        row = pair.baseline if phase == "baseline" else pair.incident
        return await loader(ScopedWindow(target=pair.target, start=row.start, end=row.end))

    return source


async def run_diagnosis(
    queue: DiagnosisQueue,
    claimed: Job,
    pair: Replay,
    model: Model,
    loader: Callable[[Window], Awaitable[Snapshot]],
    on_collect: Callable[[], None],
    catalog: Catalog = DEFAULT_CATALOG,
) -> None:
    key = claimed.diagnosis_id

    async def diagnose(store: CheckpointStore) -> Report:
        return await investigate(
            pair,
            diagnosis_id=key,
            store=store,
            loader=_live_source(pair, loader, on_collect),
            model=model,
            catalog=catalog,
            limits=claimed.limits,
        )

    started = monotonic()
    try:
        await execute(queue, claimed, diagnose)
    except LeaseLost:
        log_event(key, "worker", service=pair.target.service, since=started, error="lease_lost")
    else:
        log_event(key, "worker", service=pair.target.service, since=started)


async def recover_report(item: Job, pair: Replay, catalog: Catalog = DEFAULT_CATALOG) -> Report:
    if item.report:
        return Report.model_validate(item.report)
    reason = item.handoff_reason or "unavailable"
    if reason != "incompatible_checkpoint":
        try:
            state = item.restore()
            if state is not None:
                state.stop_reason = (
                    "deadline_exceeded" if reason in ("deadline", "time_exhausted") else reason
                )
                return await finish(pair, state, live=True, catalog=catalog)
        except IncompatibleCheckpoint:
            reason = "incompatible_checkpoint"
    report = Report(
        diagnosis_id=item.diagnosis_id,
        target=pair.target,
        execution_status="timeout" if reason in ("deadline", "time_exhausted") else "failed",
        stop_reason=reason,
        outcome="调查失败",
        evidence=[],
        gaps=[],
        summary="调查中断，请人工复核已保存证据。",
    )
    report.record_gap("interrupted", "调查中断，请人工复核检查点")
    return report


class Diagnose(Protocol):
    async def __call__(self, pair: Replay, *, diagnosis_id: str, store: WorkerStore) -> Report: ...


def manual_runner(
    catalog: Catalog,
    live_lab: bool,
    loader: Callable[[Window], Awaitable[Snapshot]],
    model: Model,
    propose: Propose | None,
    can_generate: Callable[[], bool] | None,
) -> Diagnose:
    async def run(pair: Replay, *, diagnosis_id: str, store: WorkerStore) -> Report:
        return await investigate(
            pair,
            diagnosis_id=diagnosis_id,
            store=store,
            catalog=catalog,
            limits=store.limits,
            loader=_live_source(pair, loader) if live_lab else None,
            model=model,
            propose=propose,
            can_generate=can_generate,
        )

    return run


async def run_manual(queue: DiagnosisQueue, job: Job, pair: Replay, diagnose: Diagnose) -> Job:
    async def work(store: WorkerStore) -> Report:
        return await diagnose(pair, diagnosis_id=job.diagnosis_id, store=store)

    try:
        return await execute(queue, job, work)
    except LeaseLost:
        raise
    except Exception:
        assert job.owner
        await run_sync(queue.release, job.owner)
        raise
