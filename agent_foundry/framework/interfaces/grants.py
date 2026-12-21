from typing import Protocol

from agent_foundry.framework.authorization import AgentGrant, GrantKey


class GrantStore(Protocol):
    def get_grant(self, key: GrantKey) -> AgentGrant | None: ...

    def save_grant(self, grant: AgentGrant) -> None: ...
