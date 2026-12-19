"""Scoped observations shared across read-only tools and diagnostic rules."""

from typing import Literal

from pydantic import BaseModel, JsonValue, ValidationError

from opspilot.config.catalog import ORDERS, Target
from opspilot.evidence.models import Phase, SourceFailure, Window
from opspilot.runtime import IncompatibleCheckpoint, Result

type EvidenceStatus = Literal["success"] | SourceFailure


class ToolEvidence(BaseModel):
    diagnosis_id: str
    evidence_id: str
    source: str
    target: Target = ORDERS
    origin: str = f"{ORDERS.service}.snapshot"
    phase: Phase
    window: Window
    instance: str | None
    status: EvidenceStatus
    summary: str
    values: dict[str, JsonValue]
    truncated: bool = False


def observations(results: tuple[Result, ...]) -> dict[str, ToolEvidence]:
    items: dict[str, ToolEvidence] = {}
    for r in results:
        if r.observation and (key := r.observation.data.get("check")) and isinstance(key, str):
            try:
                item = ToolEvidence.model_validate(r.observation.data.get("item"))
            except ValidationError as exc:
                raise IncompatibleCheckpoint("Invalid evidence in investigation history") from exc
            if key not in items or items[key].status != "success":
                items[key] = item
    return items
