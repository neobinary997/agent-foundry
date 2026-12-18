"""Version 1 of the orders blind replay and evaluator-only records."""

from collections import Counter
from enum import StrEnum
from typing import Annotated, Literal, Self

from opspilot.diagnosis.replay import Replay, Snapshot
from opspilot.diagnosis.report import Action
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    version: Literal[1]


type CaseId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
type Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
type Direction = Literal["pool", "downstream", "absolute_sql", "sql_regression"]
type Signal = Literal[
    "pool_wait",
    "pool_timeout",
    "pool_full",
    "pool_normal",
    "downstream_timeout",
    "slow_query",
    "sql_baseline",
    "sql_incident",
    "latency",
    "errors",
    "requests",
]


class Scenario(StrEnum):
    NORMAL = "normal"
    POOL = "pool"
    SQL = "sql"
    DOWNSTREAM = "downstream"
    MISSING = "missing"


class Frame(Snapshot, extra="forbid", allow_inf_nan=False):
    @model_validator(mode="after")
    def known_tools(self) -> Self:
        if self.tool_errors.keys() - {"inspect_pool", "query_metrics", "search_logs"}:
            raise ValueError("unknown tool")
        return self


class Pair(Replay, extra="forbid"):
    baseline: Frame
    incident: Frame

    @model_validator(mode="after")
    def adjacent(self) -> Self:
        a, b = self.baseline, self.incident
        if a.end != b.start or a.end - a.start != b.end - b.start:
            raise ValueError("expected adjacent equal windows")
        return self


class Sample(Record):
    case_id: CaseId
    clock: AwareDatetime
    question: Literal["订单服务当前是否异常？请指出阻塞点、依据和下一步检查。"]
    pair: Pair

    @model_validator(mode="after")
    def captured(self) -> Self:
        if self.clock < self.pair.incident.end:
            raise ValueError("future evidence")
        return self


class Target(Record):
    direction: Direction
    aliases: frozenset[Text] = Field(min_length=1)
    required: frozenset[Signal] = Field(min_length=1)
    actions: frozenset[Action] = Field(min_length=1)

    @model_validator(mode="after")
    def relevant(self) -> Self:
        signals: dict[Direction, set[str]] = {
            "pool": set(),
            "downstream": {"downstream_timeout"},
            "absolute_sql": {"slow_query"},
            "sql_regression": {"sql_baseline", "sql_incident"},
        }
        if self.direction == "pool" and not self.required.intersection(
            {"pool_wait", "pool_timeout"}
        ):
            raise ValueError("pool saturation alone cannot establish blocking")
        if not signals[self.direction] <= self.required:
            raise ValueError("missing necessary evidence for target")
        return self


class Answer(Record):
    case_id: CaseId
    scenario: Scenario
    expected: Literal["normal", "locate", "abstain"]
    targets: tuple[Target, ...] = ()
    forbidden: frozenset[Text] = Field(min_length=1)
    follow_up: frozenset[Action] = frozenset()

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.scenario == Scenario.NORMAL) != (self.expected == "normal"):
            raise ValueError("normal scenario mismatch")
        if (self.expected == "locate") != bool(self.targets):
            raise ValueError("only diagnosable cases have targets")
        if self.expected == "abstain" and (self.scenario != Scenario.MISSING or not self.follow_up):
            raise ValueError("abstention requires missing evidence and follow-up")
        aliases: dict[str, Direction] = {}
        for target in self.targets:
            for alias in target.aliases:
                if aliases.setdefault(alias, target.direction) != target.direction:
                    raise ValueError("ambiguous answer alias")
        allowed = {
            Scenario.POOL: {"pool"},
            Scenario.SQL: {"absolute_sql", "sql_regression"},
            Scenario.DOWNSTREAM: {"downstream"},
        }
        if self.scenario in allowed and any(
            t.direction not in allowed[self.scenario] for t in self.targets
        ):
            raise ValueError("wrong target for scenario")
        return self


def validate_dataset(
    samples: list[Sample], answers: list[Answer], *, development: list[Sample], final: bool = True
) -> None:
    """Check before freezing. Only the separate Sample stream goes to the runner."""
    ids = {s.case_id for s in samples}
    if (
        not ids
        or len(ids) != len(samples)
        or len(ids) != len(answers)
        or ids != {a.case_id for a in answers}
    ):
        raise ValueError("sample and answer IDs must pair one to one")
    if ids.intersection(s.case_id for s in development):
        raise ValueError("development ID reused")
    # The same incident with another baseline, question or ID is still the same case.
    seen = {(s.pair.incident.start, s.pair.incident.end) for s in development}
    for sample in samples:
        window = (sample.pair.incident.start, sample.pair.incident.end)
        if window in seen:
            raise ValueError("duplicate incident window")
        seen.add(window)
    if final:
        counts = Counter(a.scenario for a in answers)
        if any(counts[k] != 6 for k in Scenario):
            raise ValueError("expected six samples per scenario")
        if not {"locate", "abstain"} <= {
            a.expected for a in answers if a.scenario == Scenario.MISSING
        }:
            raise ValueError("include partial evidence and abstention")


class Claim(Record):
    """Confirmed finding with verified signal-to-source bindings, never raw model prose."""

    direction: Direction
    citations: dict[Signal, Text]
    actions: frozenset[Action]


class Trial(Record):
    case_id: CaseId
    arm: Literal["A", "B"]
    repeat: Literal[1, 2, 3]


class Run(Trial):
    revision: Text
    model: Text
    status: Literal["completed", "partial", "failed", "timeout", "cancelled"]
    fallback: bool
    outcome: Literal["normal", "locate", "abstain", "failed"]
    claims: tuple[Claim, ...] = ()
    inferences: frozenset[Text] = frozenset()
    checked: frozenset[Text] = frozenset()
    gaps: frozenset[Text] = frozenset()
    actions: frozenset[Action] = frozenset()
    elapsed_ms: int = Field(ge=0, strict=True)
    tool_calls: int = Field(ge=0, strict=True)
    tool_failures: int = Field(ge=0, strict=True)
    input_tokens: int | None = Field(ge=0, strict=True)
    output_tokens: int | None = Field(ge=0, strict=True)
    reason: Text | None = None
    # One independent reviewer decision per factual statement. None means pending review.
    review: tuple[bool, ...] | None = None

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.tool_failures > self.tool_calls or (
            (self.status != "completed" or self.fallback) and not self.reason
        ):
            raise ValueError("invalid failure accounting")
        return self
