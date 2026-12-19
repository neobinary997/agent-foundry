"""Apply lifecycle decisions and commit each coordinator transition."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from opspilot.config.catalog import ORDERS
from opspilot.evidence.models import Replay, Report, Snapshot, Window
from opspilot.notifications.dispatch import DeliveryResult, Notice
from opspilot.queue import DiagnosisQueue, Job

from .lifecycle import Alert, Investigation
from .storage import Intent, Journal, PendingNotice, Saved, event_id


class Coordination:
    def __init__(self, journal: Journal, queue: DiagnosisQueue):
        self.journal = journal
        self.engine = journal.engine
        self.life = journal.life
        self.clock = journal.clock
        self.queue = queue

    @property
    def saved(self) -> Saved:
        return self.journal.saved

    def _notice(self, job: Investigation, phase: str) -> None:
        incident = self.saved.windows[job.id].incident
        self.saved.notices.append(
            Notice.model_validate(
                {
                    "diagnosis_id": job.id,
                    "phase": phase,
                    "target": self.saved.windows[job.id].target,
                    "severity": job.severity,
                    "window": Window(start=incident.start, end=incident.end),
                }
            )
        )

    def accept(self, alerts: list[Alert]) -> None:
        with self.journal.change(alerts=alerts) as db:
            now = self.clock()
            known = set(self.life.investigations)
            active_before = self.life.active_diagnoses() if alerts else set()
            # Serialize resolution with claim, including the gap before the first
            # worker has committed its diagnosis row.
            queued = set()
            for alert in alerts:
                owner = self.life.owners.get(alert.key)
                if (
                    not owner
                    or self.life.investigations[owner].phase != "queued"
                    or owner in queued
                ):
                    continue
                try:
                    claimed = self.queue.get(owner, session=db)
                except KeyError:
                    continue
                if claimed.status == "queued":
                    queued.add(owner)
                elif claimed.status in ("running", "completed") or (
                    claimed.status == "handoff" and claimed.owner
                ):
                    self._started(self.life.investigations[owner], db)
            decisions = self.life.receive(alerts, now)
            if not alerts and not decisions:
                return
            for key, job in self.life.investigations.items():
                if key in known:
                    continue
                # Fix the window at first receipt, never at delayed queue admission.
                end = now
                start = min(now - timedelta(seconds=30), max(job.anchor, now - timedelta(hours=1)))
                self.saved.budgets[key] = self.queue.settings.limits
                self.saved.windows[key] = Replay(
                    target=job.target or ORDERS,
                    baseline=Snapshot.model_validate(
                        {"start": start - (end - start), "end": start}
                    ),
                    incident=Snapshot.model_validate({"start": start, "end": end}),
                )
                self.journal.mark(db, key, "firing")
            affected = {}
            for d in decisions:
                key = d.diagnosis_id
                job = self.life.investigations[key]
                self.journal.mark(db, key, d.action)
                if d.action == "cancel" and key in queued:
                    self.queue.update_queued(key, [], severe=False, session=db)
                    continue
                if d.action in ("enqueue", "update", "cancel") and key not in self.saved.dirty:
                    self.saved.dirty.append(key)
                if d.action in ("recover", "reuse", "supplement"):
                    affected[key] = job
            if affected:
                # Resolve the entire batch before updating cards, including out-of-order events.
                active_after = self.life.active_diagnoses()
                changed = active_before ^ active_after
                for key, job in affected.items():
                    if key in changed and job.phase in ("running", "completed"):
                        self._notice(job, "reactivated" if key in active_after else "recovered")
            self.journal.save(db)

    def sync_queue(self) -> None:
        with Session(self.engine) as db:
            keys = list(db.scalars(select(Intent.key).order_by(Intent.sequence)))
        for key in keys:
            with self.journal.change(key=key) as db:
                intent = db.scalar(select(Intent).where(Intent.key == key))
                if not intent:
                    continue
                job = self.life.investigations[key]
                active = [event_id(k) for k in job.events if k not in self.life.resolutions]
                severe = job.severity == "critical"
                if active:
                    self.queue.enqueue(
                        key, active, severe=severe, limits=self.saved.budgets[key], session=db
                    )
                try:
                    self.queue.update_queued(key, active, severe=severe, session=db)
                except KeyError:
                    if job.phase != "cancelled":
                        raise
                db.delete(intent)

    def _started(self, job: Investigation, db: Session) -> None:
        pair = self.saved.windows[job.id]
        self.life.started(job.id, pair.incident.start, pair.incident.end)
        self.journal.start(db, job, pair)
        self._notice(job, "started")

    def reconcile(self, item: Job, report: Report | None) -> None:
        key = item.diagnosis_id
        with self.journal.change(key=key) as db:
            job = self.life.investigations[key]
            if job.phase in ("completed", "cancelled") or (
                item.status == "running" and job.phase == "running"
            ):
                return
            if item.handoff_reason == "queue_timeout":
                job.phase = "cancelled"
                self._notice(job, "queue_timeout")
                self.journal.mark(db, key, "queue_timeout")
            else:
                if job.phase == "queued":
                    self._started(job, db)
                    db.flush()
                if item.status == "running":
                    self.journal.save(db)
                    return
                assert report is not None
                self.journal.archive(db, key, report)
                self.life.completed(key, self.clock())
                self._notice(job, "finished")
            if item.status == "handoff":
                self.journal.mark(db, key, "handoff")
            self.saved.archived.add(key)
            self.journal.save(db)

    def claim(self, worker: str) -> Job | None:
        item = self.queue.claim(worker)
        if item is None:
            return None
        with self.journal.change(key=item.diagnosis_id) as db:
            job = self.life.investigations[item.diagnosis_id]
            if job.phase == "queued":
                self._started(job, db)
            else:
                self.journal.mark(db, job.id, "takeover")
            self.journal.save(db)

        return item

    def record_delivery(self, db: Session, key: str, result: DeliveryResult, retry: bool) -> None:
        assert result.phase is not None
        match result.status:
            case "delivered":
                action = "notification:retry" if retry else f"notification:{result.phase}"
            case "retry_scheduled" if not retry:
                action = f"pending:{result.phase}"
            case "permanent_failure":
                action = f"notification_failed:{result.phase}"
            case "exhausted":
                action = f"notification_exhausted:{result.phase}"
            case _:
                return
        self.journal.mark(db, key, action)

    def acknowledge_notice(self, sequence: int) -> None:
        with Session(self.engine) as db, db.begin():
            row = db.get(PendingNotice, sequence, with_for_update=True)
            if row:
                db.delete(row)
