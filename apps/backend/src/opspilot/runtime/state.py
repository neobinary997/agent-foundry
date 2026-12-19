from typing import Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    model_validator,
)


class ModelError(Exception):
    """The provider did not return a usable decision."""

    def __init__(self, message: str, usage: tuple[int, int] | None = None):
        super().__init__(message)
        self.usage = usage


class TokenLimit(ModelError):
    """Insufficient remaining tokens for the next request."""


class Value(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Task(Value):
    format_version: Literal[1] = 1
    scope: str = ""
    diagnosis_id: str = Field(min_length=1)
    service: str = Field(min_length=1)
    objective: str
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("empty investigation window")
        return self


class Call(Value):
    id: str = Field(min_length=1)
    name: str
    arguments: dict[str, JsonValue]


class Decision(Value):
    calls: tuple[Call, ...] = ()
    input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt


class Observation(Value):
    summary: str
    evidence_refs: tuple[str, ...] = ()
    # Retain rule inputs across checkpoints without sending them to the model.
    data: dict[str, JsonValue] = {}


class Result(Value):
    id: str
    name: str
    status: Literal["success", "invalid_argument", "denied", "timeout", "error", "budget_exhausted"]
    observation: Observation | None = None
    cached: bool = False


class Verdict(Value):
    progress: bool
    pending_checks: tuple[str, ...] = ()
    sufficient: bool = False
    exhausted: bool = False
    assessment: str = ""


MAX_LOG_SAMPLES = 20


class Limits(Value):
    format_version: Literal[1] = 1
    model_config = ConfigDict(allow_inf_nan=False)
    log_samples: PositiveInt = Field(default=MAX_LOG_SAMPLES, le=MAX_LOG_SAMPLES)
    calls: PositiveInt = 8
    tokens: PositiveInt = 16000
    seconds: PositiveFloat = 60
    deadline_seconds: PositiveFloat = 120
    tool_timeout: PositiveFloat = 10
    context_chars: PositiveInt = 8000


DEFAULT_LIMITS = Limits()


class Context(Value):
    instructions: str = Field(default="", exclude=True)
    log_samples: PositiveInt = DEFAULT_LIMITS.log_samples
    task: Task
    tools: dict[str, dict[str, JsonValue]]
    results: tuple[Result, ...] = ()
    evidence_refs: tuple[str, ...] = ()
    pending_checks: tuple[str, ...] = ()
    remaining_calls: int = 0
    remaining_tokens: int = 0
    remaining_seconds: float = 0


class Event(Value):
    diagnosis_id: str
    round: int
    kind: str
    status: str
    call_id: str | None = None
    tool: str | None = None
    duration_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    evidence_refs: tuple[str, ...] = ()
    cached: bool = False
    assessment: str = ""
    pending_checks: tuple[str, ...] = ()
    no_progress: int = 0


class State(BaseModel):
    format_version: Literal[1] = 1
    task: Task
    limits: Limits
    deadline: AwareDatetime
    round: int = 0
    phase: Literal["decide", "execute", "evaluate", "stopped"] = "decide"
    calls_used: NonNegativeInt = 0
    tokens_used: NonNegativeInt = 0
    reserved_tokens: NonNegativeInt = 0
    active_since: AwareDatetime | None = None
    elapsed: float = Field(default=0, ge=0, allow_inf_nan=False)
    no_progress: int = 0
    fallback: bool = False
    fallback_attempts: tuple[str, ...] = ()
    stop_reason: str | None = None
    plan: tuple[Call, ...] = ()
    attempts: dict[str, int] = {}
    results: dict[str, Result] = {}
    history: list[Result] = []
    evidence_refs: list[str] = []
    pending_checks: tuple[str, ...] = ()
    events: list[Event] = []
    cache: dict[str, Result] = {}
