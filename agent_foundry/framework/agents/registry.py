from agent_foundry.framework.audit import AuditReason
from agent_foundry.framework.interfaces.agents import AgentStore, Draft


class DraftConfigurationError(ValueError):
    def __init__(self, reason: AuditReason, message: str) -> None:
        self.reason = reason
        super().__init__(message)


class DraftNotFound(LookupError):
    pass


class AgentRegistry:
    def __init__(self, agents: AgentStore) -> None:
        self._agents = agents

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
