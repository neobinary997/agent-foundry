"""Trusted read-only providers. Only the registry supplies investigation scope."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from opspilot.config.catalog import Target
from opspilot.evidence.models import Phase
from opspilot.evidence.observations import ToolEvidence


class ScopedQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service: str
    window: Phase
    instance: str | None = None


@dataclass(frozen=True)
class Scope:
    diagnosis_id: str
    target: Target
    start: datetime
    end: datetime


@dataclass(frozen=True)
class Toolset:
    name: str
    queries: Mapping[str, type[ScopedQuery]]
    read: Callable[[Scope, str, ScopedQuery], Awaitable[ToolEvidence]]
    requires: frozenset[str] = frozenset()
