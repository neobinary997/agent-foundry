from collections.abc import Mapping
from enum import StrEnum

from agent_foundry.framework.authorization import PrincipalKind

from .identity import TrustedIdentity


class Account(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    TESTER = "tester"
    USER = "user"
    AUDITOR = "auditor"


# 岗位权限随账号固定。tester 对指定 Agent 的动作由授权服务管理。
_PERMISSIONS: dict[Account, frozenset[str]] = {
    Account.ADMIN: frozenset(
        {
            "agent.create",
            "resource.manage",
            "grant.manage",
            "audit.read",
            "agent.edit.all",
            "agent.debug.all",
            "agent.invoke.all",
            "history.read_own.all",
            "session.manage_all",
        }
    ),
    Account.DEVELOPER: frozenset(
        {"agent.create", "agent.edit.all", "agent.debug.all", "history.read_own.all"}
    ),
    Account.TESTER: frozenset(),
    Account.USER: frozenset({"agent.invoke.all", "history.read_own.all"}),
    Account.AUDITOR: frozenset({"audit.read"}),
}
DEVELOPMENT_ACCOUNTS = tuple(_PERMISSIONS)
DEVELOPMENT_SCOPE = "development"


class MockIdentitySource:
    """仅在开发环境显式注入，宿主标识由可信测试入口提供。"""

    def __init__(self, identities: Mapping[str, TrustedIdentity] | None = None) -> None:
        if identities is not None:
            self._identities = dict(identities)
            return
        self._identities = {}
        for account, permissions in _PERMISSIONS.items():
            employee = TrustedIdentity(
                PrincipalKind.USER, account.value, DEVELOPMENT_SCOPE, permissions
            )
            for prefix in ("", "web:", "feishu:"):
                self._identities[prefix + account] = employee

    def identify(self, host_context: object, /) -> TrustedIdentity | None:
        if not isinstance(host_context, str):
            return None
        return self._identities.get(host_context)
