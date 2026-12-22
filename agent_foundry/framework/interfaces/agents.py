from dataclasses import dataclass
from typing import Protocol, TypedDict

from agent_foundry.framework.authorization.grants import valid_identifier

DEFAULT_APPLICATION_REVISION = "generic-v1"


@dataclass(frozen=True, slots=True)
class Agent:
    agent_id: str
    name: str
    enabled: bool = True
    active_plan_id: str | None = None
    current_release_seq: int | None = None


@dataclass(frozen=True, slots=True)
class BotBinding:
    agent_id: str
    version: int


@dataclass(frozen=True, slots=True)
class Draft:
    agent_id: str
    version: int
    instructions: str | None = None
    engine: str | None = None
    resources: tuple[tuple[str, int], ...] = ()
    application_revision: str | None = DEFAULT_APPLICATION_REVISION

    def validate_resources(self) -> None:
        if type(self.resources) is not tuple:
            raise ValueError("资源绑定类型无效")
        seen: set[str] = set()
        for binding in self.resources:
            if type(binding) is not tuple or len(binding) != 2:
                raise ValueError("资源绑定无效")
            resource_id, revision = binding
            if (
                not valid_identifier(resource_id)
                or type(revision) is not int
                or not 1 <= revision < 2**63
                or resource_id in seen
            ):
                raise ValueError("资源绑定无效")
            seen.add(resource_id)


class DraftConflict(RuntimeError):
    """草稿已被修改，请基于最新修订重试。"""


class DraftChanges(TypedDict, total=False):
    instructions: str | None
    engine: str | None
    resources: tuple[tuple[str, int], ...]
    application_revision: str | None


class AgentStore(Protocol):
    def get_bot_binding(self, scope: str, bot_id: str) -> BotBinding | None: ...

    def save_bot_binding(self, scope: str, bot_id: str, binding: BotBinding) -> None: ...

    def insert_agent(self, agent: Agent) -> None: ...

    def append_draft(self, draft: Draft) -> None: ...

    def get_agent(self, agent_id: str) -> Agent | None: ...

    def list_agents(self) -> tuple[Agent, ...]: ...

    def list_draft_versions(self, agent_id: str) -> tuple[int, ...]: ...

    def get_draft(self, agent_id: str, version: int) -> Draft | None: ...


@dataclass(frozen=True, slots=True)
class DraftBinding:
    agent_id: str
    version: int
    engine: str
    resource_id: str
    provider_revision: int
    application_revision: str
    configuration_fingerprint: str
