from collections.abc import Callable
from typing import Never

from agent_foundry.framework.audit import AuditReason
from agent_foundry.framework.interfaces.agents import Agent, AgentStore, Draft


class DraftConfigurationError(ValueError):
    def __init__(self, reason: AuditReason, message: str) -> None:
        self.reason = reason
        super().__init__(message)


class DraftNotFound(LookupError):
    pass


class NoRelease(LookupError):
    pass


class AgentRegistry:
    def __init__(self, agents: AgentStore) -> None:
        self._agents = agents

    @staticmethod
    def _has_pointer(agent: Agent) -> bool:
        return agent.enabled and agent.current_release_seq is not None

    def list_released(self, can_invoke: Callable[[str], bool]) -> tuple[str, ...]:
        candidates = tuple(
            agent.agent_id
            for agent in self._agents.list_agents()
            if self._has_pointer(agent) and can_invoke(agent.agent_id)
        )
        for agent_id in candidates:
            self.resolve_release(agent_id)
        return candidates

    def resolve_release(self, agent_id: str) -> Never:
        agent = self._agents.get_agent(agent_id)
        if agent is None or not self._has_pointer(agent):
            raise NoRelease("Agent 无正式版本")
        # P1 尚无发布记录，孤立指针不能作为正式入口。
        raise LookupError("正式发布记录不可用")

    def resolve_draft(self, agent_id: str, version: int) -> Draft:
        if type(version) is not int or version < 1:
            raise DraftConfigurationError(AuditReason.INVALID_CONFIG, "草稿修订无效")
        agent = self._agents.get_agent(agent_id)
        if agent is None:
            raise DraftNotFound("Agent 不存在")
        if not agent.enabled:
            raise DraftConfigurationError(AuditReason.AGENT_DISABLED, "Agent 已停用")
        stored = self._agents.get_draft(agent_id, version)
        if stored is None:
            raise DraftNotFound("草稿不存在")
        return stored
