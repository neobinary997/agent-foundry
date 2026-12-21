from datetime import datetime
from typing import Protocol

from agent_foundry.framework.authorization import AgentGrant, GrantKey


class GrantStore(Protocol):
    def get_grant(self, key: GrantKey, *, at: datetime | None = None) -> AgentGrant | None: ...

    def get_grant_record(self, key: GrantKey) -> AgentGrant | None:
        """供授权管理读取原记录，含已撤销和过期的授权。"""
        ...

    def save_grant(self, grant: AgentGrant) -> None: ...
