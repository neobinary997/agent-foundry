"""One durable alert coordinator and independently leased diagnosis workers per lab."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4

from sqlalchemy import Engine

from opspilot.catalog import DEFAULT_CATALOG, Catalog
from opspilot.diagnosis.investigate import offline
from opspilot.diagnosis.lab import load
from opspilot.diagnosis.models import Snapshot, Window
from opspilot.notifications.dispatch import Notifications, Transport
from opspilot.operations import run_sync
from opspilot.queue import DiagnosisQueue, Settings
from opspilot.queue.worker import recover_report, run_diagnosis
from opspilot.runtime import Limits
from opspilot.runtime.loop import Model

from .application import create_app as create_app
from .coordination import Coordination
from .lifecycle import RULES as RULES
from .lifecycle import Alert, Lifecycle, rules_for
from .storage import Coordinator as Coordinator
from .storage import Journal
from .storage import Saved as Saved
from .storage import Timeline as Timeline
from .storage import event_id as event_id


def utc() -> datetime:
    return datetime.now(UTC)


class Pipeline:
    def __init__(
        self,
        engine: Engine,
        transport: Transport | Mapping[str, Transport],
        *,
        base_url: str,
        subject: str,
        catalog: Catalog = DEFAULT_CATALOG,
        lifecycle: Lifecycle | None = None,
        queue: DiagnosisQueue | None = None,
        clock: Callable[[], datetime] = utc,
        loader: Callable[[Window], Awaitable[Snapshot]] = load,
        model: Model = offline,
        limits: Limits | None = None,
    ):
        self.engine = engine
        self.clock = clock
        self.subject = subject
        self.loader = loader
        self.model = model
        self.queue = queue or DiagnosisQueue(engine, Settings(limits=limits or Limits()))
        self.limits = self.queue.settings.limits
        self.catalog = catalog
        self.life = lifecycle or Lifecycle(rules_for(catalog))
        self.notify = Notifications(engine, transport, base_url, catalog=catalog)
        self.worker = uuid4().hex
        self.lock = asyncio.Lock()
        self.ready = asyncio.Event()
        self.tasks: set[asyncio.Task[None]] = set()
        self._reload_required = False
        self.journal = Journal(engine, clock, self.life, subject)
        self.coordinator = Coordination(self.journal, self.queue)

    @property
    def saved(self) -> Saved:
        return self.journal.saved

    @asynccontextmanager
    async def _coordinating(self) -> AsyncIterator[None]:
        async with self.lock:
            # An operation can commit several transactions. If interrupted, resume from
            # the last successful commit, even when the database was down at failure.
            if self._reload_required:
                await run_sync(self.journal.restore)
            self._reload_required = True
            yield
            self._reload_required = False
            if self.saved.notices:
                self.ready.set()

    async def receive(self, alerts: list[Alert]) -> None:
        scoped = []
        for alert in alerts:
            target = (
                self.catalog.lookup(alert.target).target
                if alert.target
                else self.catalog.resolve(alert.service).target
            )
            if target.service != alert.service:
                raise ValueError("alert outside target")
            scoped.append(alert.model_copy(update={"target": target}))
        async with self._coordinating():
            await self._reconcile()
            await run_sync(self.coordinator.accept, scoped)
            await run_sync(self.coordinator.sync_queue)

    async def _reconcile(self) -> None:
        for task in list(self.tasks):
            if task.done():
                self.tasks.remove(task)
                task.result()
        for item in await run_sync(self.queue.jobs, "running", "completed", "handoff"):
            key = item.diagnosis_id
            if key in self.saved.archived or key not in self.life.investigations:
                continue
            job = self.life.investigations[key]
            if item.status == "running" and job.phase == "running":
                continue

            report = None
            if item.status != "running" and item.handoff_reason != "queue_timeout":
                report = await recover_report(item, self.saved.windows[key], catalog=self.catalog)
            await run_sync(self.coordinator.reconcile, item, report)

    async def tick(self) -> None:
        async with self._coordinating():
            await run_sync(self.coordinator.accept, [])
            await run_sync(self.coordinator.sync_queue)
            await self._reconcile()
            while len(self.tasks) < self.queue.settings.concurrency:
                item = await run_sync(self.coordinator.claim, self.worker)
                if item is None:
                    break
                key = item.diagnosis_id
                self.tasks.add(
                    asyncio.create_task(
                        run_diagnosis(
                            self.queue,
                            item,
                            self.saved.windows[key],
                            self.model,
                            self.loader,
                            partial(self.journal.record, key, "collect"),
                            catalog=self.catalog,
                        )
                    )
                )

    async def deliver(self) -> None:
        for key in await run_sync(self.notify.pending):
            if await run_sync(self.notify.retry, key):
                await run_sync(self.journal.record, key, "notification:retry")
        while True:
            async with self._coordinating():
                if not self.saved.notices:
                    return
                notice = self.saved.notices[0]
            sent = await run_sync(self.notify.publish, notice)
            async with self._coordinating():
                await run_sync(self.coordinator.delivered, notice, sent)

    async def serve(self) -> None:
        async def poll(operation: Callable[[], Awaitable[None]], delay: float) -> None:
            while True:
                await operation()
                if operation == self.deliver:
                    try:
                        await asyncio.wait_for(self.ready.wait(), timeout=delay)
                    except TimeoutError:
                        continue
                    self.ready.clear()
                else:
                    await asyncio.sleep(delay)

        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(poll(self.tick, 0.25))
                group.create_task(poll(self.deliver, 1))
        finally:
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
