from dataclasses import dataclass
from typing import Protocol, TypedDict


@dataclass(frozen=True, slots=True)
class Agent:
    agent_id: str
    name: str
    enabled: bool = True
    active_plan_id: str | None = None
    current_release_seq: int | None = None


@dataclass(frozen=True, slots=True)
class Draft:
    agent_id: str
    version: int
    instructions: str | None = None
    engine: str | None = None
    resources: tuple[tuple[str, int], ...] = ()


class DraftConflict(RuntimeError):
    """草稿已被修改，请基于最新修订重试。"""


class DraftChanges(TypedDict, total=False):
    instructions: str | None
    engine: str | None


class AgentStore(Protocol):
    def insert_agent(self, agent: Agent) -> None: ...

    def append_draft(self, draft: Draft) -> None: ...

    def get_agent(self, agent_id: str) -> Agent | None: ...

    def get_draft(self, agent_id: str, version: int) -> Draft | None: ...
