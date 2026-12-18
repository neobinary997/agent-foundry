"""Scoped observations shared across read-only tools and diagnostic rules."""

from typing import Literal

from pydantic import BaseModel, JsonValue

from opspilot.catalog import ORDERS, Target

from .models import Phase, SourceFailure, Window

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
