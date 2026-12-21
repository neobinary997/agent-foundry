from collections.abc import Mapping

from agent_foundry.framework.authorization import PrincipalKind

from .identity import TrustedIdentity


class MockIdentitySource:
    """仅供本地开发和离线测试。默认使用固定身份，传入映射时只接受已登记的宿主标识。"""

    def __init__(self, identities: Mapping[str, TrustedIdentity] | None = None) -> None:
        self._identities = None if identities is None else dict(identities)

    def identify(self, host_context: object, /) -> TrustedIdentity | None:
        if self._identities is None:
            return TrustedIdentity(PrincipalKind.USER, "dev-user", "development")
        if not isinstance(host_context, str):
            return None
        return self._identities.get(host_context)
