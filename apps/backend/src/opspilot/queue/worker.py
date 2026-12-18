"""Lease-fenced Runtime execution for one claimed diagnosis."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from opspilot.diagnosis.replay import Report
from opspilot.runtime import CheckpointStore, State

from . import BudgetExhausted, DiagnosisQueue, Job, Lease, LeaseLost, Progress


class WorkerStore:
    def __init__(self, queue: DiagnosisQueue, lease: Lease):
        self.queue = queue
        self.lease = lease

    async def transact[T](self, operation: Callable[[], T]) -> T:
        # In-memory SQLite tests use the thread that owns the connection.
        if self.queue.engine.dialect.name == "sqlite":
            return operation()
        return await asyncio.to_thread(operation)

    @staticmethod
    def _bound(state: State, job: Job, now: datetime) -> None:
        assert job.deadline is not None
        state.deadline = min(state.deadline, datetime.now(UTC) + (job.deadline - now))
        state.elapsed = max(state.elapsed, 60 - job.remaining.total_seconds())
        state.limits = state.limits.model_copy(
            update={
                "seconds": min(60.0, state.limits.seconds),
                "calls": min(state.calls_used + job.calls_left, state.limits.calls),
            }
        )

    async def load(self, diagnosis_id: str) -> State | None:
        if diagnosis_id != self.lease.diagnosis_id:
            raise ValueError("Wrong diagnosis")

        def read() -> State | None:
            with self.queue._write(self.lease) as (job, now):
                if job.runtime_checkpoint is None:
                    return None
                state = State.model_validate_json(job.runtime_checkpoint)
                # Heartbeat accounting already excludes recovery wait. Preserve all
                # call and token reservations, but don't charge the expired lease twice.
                state.active_since = None
                self._bound(state, job, now)
                return state

        return await self.transact(read)

    async def save(self, state: State) -> None:
        if state.task.diagnosis_id != self.lease.diagnosis_id:
            raise ValueError("Wrong diagnosis")
        if state.stop_reason == "cancelled":
            # Process shutdown must leave the last committed step resumable.
            return

        def write() -> None:
            with self.queue._write(self.lease) as (job, now):
                previous = (
                    State.model_validate_json(job.runtime_checkpoint)
                    if job.runtime_checkpoint
                    else None
                )
                extra = state.calls_used - (previous.calls_used if previous else 0)
                if extra < 0 or extra > job.calls_left:
                    raise BudgetExhausted(self.lease.diagnosis_id)
                job.calls_left -= extra
                if previous is None:
                    self._bound(state, job, now)
                job.remaining = min(job.remaining, timedelta(seconds=max(0, 60 - state.elapsed)))
                job.runtime_checkpoint = state.model_dump_json()
                job.progress = Progress(
                    completed=tuple(r.id for r in state.history if r.status == "success"),
                    evidence=tuple(state.evidence_refs),
                    validation={
                        "phase": state.phase,
                        "reason": state.stop_reason,
                        "round": state.round,
                    },
                    pending=state.pending_checks,
                )

        await self.transact(write)


async def execute(
    queue: DiagnosisQueue, claimed: Job, callback: Callable[[CheckpointStore], Awaitable[Report]]
) -> Job:
    """Run one callback while renewing its lease; a lost lease cancels in-flight work."""
    lease = claimed.owner
    if not lease or claimed.status != "running":
        raise LeaseLost(claimed.diagnosis_id)
    store = WorkerStore(queue, lease)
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
        report = work.result()
        if report.diagnosis_id != lease.diagnosis_id:
            raise ValueError("Wrong report")
        return await store.transact(lambda: queue.finish(lease, report.model_dump(mode="json")))
    finally:
        work.cancel()
        heartbeat.cancel()
        await asyncio.gather(work, heartbeat, return_exceptions=True)
