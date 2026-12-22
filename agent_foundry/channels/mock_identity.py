from collections.abc import Callable, Iterable, Mapping
from copy import copy
from enum import StrEnum

from agent_foundry.framework.authorization import PrincipalKind

from .identity import ExternalIdentity, TrustedIdentity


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
            "bot.manage",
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
    """已登记的应用逐次读取实例映射。其他入口仅接受宿主显式绑定的完整外部身份。

    例如，将两个已认证的外部身份绑定到同一开发账号：

        MockIdentitySource(bindings=[
            (ExternalIdentity("web", "console", "tester"), Account.TESTER),
            (ExternalIdentity("feishu", "bot", "ou_test"), Account.TESTER),
        ])

    外部身份各字段不能为空或带首尾空白，渠道名须通过 validate_channel。
    非法或冲突绑定拒绝加载。未绑定时 identify 返回 None，由 resolve_call_context
    拒绝请求。隔离测试可单独传入 identities 替换固定账号目录。
    """

    def __init__(
        self,
        identities: Mapping[str, TrustedIdentity] | None = None,
        *,
        bindings: Iterable[tuple[ExternalIdentity, Account]] = (),
    ) -> None:
        self._lookup: Callable[[ExternalIdentity], tuple[str, str | None] | None] | None = None
        self._bindings: dict[ExternalIdentity, Account] = {}
        for external, account in bindings:
            if not isinstance(external, ExternalIdentity) or not isinstance(account, Account):
                raise ValueError("绑定必须指定完整外部身份和固定账号")
            if self._bindings.setdefault(external, account) != account:
                raise ValueError("同一外部身份不能绑定多个账号")
        if identities is not None:
            if self._bindings:
                raise ValueError("隔离测试身份不能与固定账号绑定混用")
            self._identities = dict(identities)
            return
        self._identities = {}
        for account, permissions in _PERMISSIONS.items():
            self._identities[account.value] = TrustedIdentity(
                PrincipalKind.USER, account.value, DEVELOPMENT_SCOPE, permissions
            )

    def employee_exists(self, scope: str, account: str) -> bool:
        identity = self._identities.get(account)
        return identity is not None and identity.scope == scope

    def with_mappings(
        self, lookup: Callable[[ExternalIdentity], tuple[str, str | None] | None]
    ) -> "MockIdentitySource":
        source = copy(self)
        source._lookup = lookup
        return source

    def identify(self, host_context: object, /) -> TrustedIdentity | None:
        if isinstance(host_context, ExternalIdentity):
            if self._lookup is not None:
                mapping = self._lookup(host_context)
                if mapping is not None:
                    scope, employee = mapping
                    if employee is None or not self.employee_exists(scope, employee):
                        return None
                    return self._identities.get(employee)
            # Web 登录和隔离测试由宿主显式绑定。已登记实例即使解绑也不会走到这里。
            account = self._bindings.get(host_context)
            return self._identities[account] if account is not None else None
        if not isinstance(host_context, str):
            return None
        return self._identities.get(host_context)
