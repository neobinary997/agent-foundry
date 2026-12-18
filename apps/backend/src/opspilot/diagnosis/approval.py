"""Isolated approval simulation. No action executor or model-facing tool."""

from datetime import datetime
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import AwareDatetime, Field

from opspilot.runtime.state import Value


class RestartProposal(Value):
    id: str = Field(default_factory=lambda: uuid4().hex)
    service: Literal["orders"]
    action: Literal["restart"] = "restart"
    instance: Literal["orders-1"]
    diagnosis_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    risk: Literal["service_interruption"] = "service_interruption"
    expires: AwareDatetime


class Audit(Value):
    proposal_id: str
    diagnosis_id: str
    service: str
    timestamp: AwareDatetime
    result: Literal["simulated_restart_approved"] = "simulated_restart_approved"


class Simulation:
    def __init__(self) -> None:
        self._lock = Lock()
        self._pending: dict[str, RestartProposal] = {}
        self._audit: list[Audit] = []

    def propose(self, diagnosis_id: str, expires: datetime) -> RestartProposal:
        proposal = RestartProposal(
            service="orders", instance="orders-1", diagnosis_id=diagnosis_id, expires=expires
        )
        with self._lock:
            self._pending[proposal.id] = proposal
        return proposal

    @property
    def audit(self) -> tuple[Audit, ...]:
        with self._lock:
            return tuple(self._audit)

    def decide(self, proposal: RestartProposal, *, approve: bool, now: datetime) -> Audit | None:
        with self._lock:
            pending = self._pending.get(proposal.id)
            if not pending or pending != proposal:
                return None
            if now.utcoffset() is None:
                raise ValueError("expected aware clock")
            del self._pending[proposal.id]
            if approve is not True or now >= pending.expires:
                return None
            event = Audit(
                proposal_id=pending.id,
                diagnosis_id=pending.diagnosis_id,
                service=pending.service,
                timestamp=now,
            )
            self._audit.append(event)
            return event
