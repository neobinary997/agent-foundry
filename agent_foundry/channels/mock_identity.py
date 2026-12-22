from collections.abc import Iterable, Mapping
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
    """启动时从可信配置加载绑定快照。用成对的记录保留重复键，以便检查冲突。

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
            employee = TrustedIdentity(
                PrincipalKind.USER, account.value, DEVELOPMENT_SCOPE, permissions
            )
            for prefix in ("", "web:", "feishu:"):
                self._identities[prefix + account] = employee

    def identify(self, host_context: object, /) -> TrustedIdentity | None:
        if isinstance(host_context, ExternalIdentity):
            account = self._bindings.get(host_context)
            return self._identities[account] if account is not None else None
        if not isinstance(host_context, str):
            return None
        return self._identities.get(host_context)
