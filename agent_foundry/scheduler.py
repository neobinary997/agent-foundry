"""Bounded FIFO scheduling on the framework's event loop."""

import asyncio
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from .runs import AgentRun


@dataclass
class _Job:
    session_id: str
    timer: asyncio.TimerHandle
    task: asyncio.Task[None] | None = None
    running: bool = False


class Scheduler:
    def __init__(
        self,
        max_concurrency: int,
        max_queue: int,
        queue_timeout: float,
        expire: Callable[[str], None],
        release: Callable[[str], None],
    ) -> None:
        if type(max_concurrency) is not int or max_concurrency <= 0:
            raise ValueError("max_concurrency 必须是正整数")
        if type(max_queue) is not int or max_queue < 0:
            raise ValueError("max_queue 必须是非负整数")
        if (
            isinstance(queue_timeout, bool)
            or not isinstance(queue_timeout, (int, float))
            or not math.isfinite(queue_timeout)
            or queue_timeout <= 0
        ):
            raise ValueError("queue_timeout 必须是有限正数")
        self._slots = asyncio.Semaphore(max_concurrency)
        self._capacity = max_concurrency + max_queue
        self._queue_timeout = queue_timeout
        self._expire = expire
        self._release = release
        self._jobs: dict[str, _Job] = {}

    def check_capacity(self) -> None:
        if len(self._jobs) >= self._capacity:
            raise asyncio.QueueFull("执行队列已满")

    def _remove(self, run_id: str) -> None:
        job = self._jobs.pop(run_id, None)
        if job is not None:
            self._release(job.session_id)

    def expired(self, run_id: str) -> bool:
        return asyncio.get_running_loop().time() >= self._jobs[run_id].timer.when()

    def submit(self, run: AgentRun, timeout: float, drive: Callable[[], Awaitable[None]]) -> None:
        loop = asyncio.get_running_loop()
        timer = loop.call_later(self._queue_timeout, self._expire, run.id)
        job = self._jobs[run.id] = _Job(run.session_id, timer)

        async def execute() -> None:
            try:
                async with self._slots:
                    timer.cancel()
                    if self.expired(run.id):
                        self._expire(run.id)
                        return
                    job.running = True
                    job.timer = loop.call_later(timeout, self._expire, run.id)
                    await drive()
            finally:
                job.timer.cancel()
                self._remove(run.id)

        job.task = asyncio.create_task(execute())

    def cancel(self, run_id: str) -> None:
        job = self._jobs[run_id]
        job.timer.cancel()
        if job.task is not None:
            job.task.cancel()
        # Cancellation before the first task step bypasses its finally block.
        if not job.running:
            self._remove(run_id)
