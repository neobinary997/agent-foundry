import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import uuid4

from agent_foundry.framework.authorization import CallContext, PrincipalKind


def validate_channel(channel: str) -> None:
    """校验宿主配置的渠道名，字符范围与审计目标标识一致。"""
    if not isinstance(channel, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]+", channel):
        raise ValueError("无效的渠道标识")


@dataclass(frozen=True, slots=True)
class ExternalIdentity:
    """由渠道适配器在认证成功后构造，三个字段均参与精确匹配。"""

    channel: str
    application_id: str
    external_id: str

    def __post_init__(self) -> None:
        validate_channel(self.channel)
        if not CallContext.valid_identity_field(self.application_id):
            raise ValueError("无效的应用标识")
        if not CallContext.valid_identity_field(self.external_id):
            raise ValueError("无效的外部用户标识")


@dataclass(frozen=True, slots=True)
class TrustedIdentity:
    principal_kind: PrincipalKind
    principal_id: str
    scope: str
    permissions: frozenset[str] = frozenset()


class IdentitySource[Host](Protocol):
    def identify(self, host_context: Host, /) -> TrustedIdentity | None:
        """从可信宿主核验主体、范围和权限，验证失败时返回 None。"""
        ...


type DenialReason = Literal[
    "unauthenticated", "invalid_input", "permission_denied", "history_unavailable"
]


class ChannelHost(Protocol):
    @property
    def identity_source(self) -> IdentitySource[object]: ...

    def record_channel_denial(
        self,
        channel: str,
        request_id: str,
        reason: DenialReason,
        context: CallContext | None = None,
    ) -> None: ...


class IdentityRejected(PermissionError):
    def __init__(self, request_id: str, reason: str) -> None:
        self.request_id = request_id
        self.reason = reason
        super().__init__(reason)


def resolve_call_context[Host](source: IdentitySource[Host], host_context: Host) -> CallContext:
    request_id = uuid4().hex
    try:
        identity = source.identify(host_context)
    except Exception as error:
        raise IdentityRejected(request_id, "identity_source_failure") from error
    if identity is None:
        raise IdentityRejected(request_id, "unauthenticated")
    if not isinstance(identity, TrustedIdentity) or (
        not isinstance(identity.principal_kind, PrincipalKind)
        or not CallContext.valid_identity_field(identity.principal_id)
    ):
        raise IdentityRejected(request_id, "invalid_principal")
    if not CallContext.valid_identity_field(identity.scope):
        raise IdentityRejected(request_id, "invalid_scope")
    if not isinstance(identity.permissions, frozenset) or not all(
        CallContext.valid_identity_field(permission) for permission in identity.permissions
    ):
        raise IdentityRejected(request_id, "invalid_permissions")
    return CallContext(
        principal_kind=identity.principal_kind,
        principal_id=identity.principal_id,
        scope=identity.scope,
        permissions=identity.permissions,
        request_id=request_id,
    )


def dispatch[Host, Message, Result](
    source: IdentitySource[Host],
    host_context: Host,
    message: Message,
    handle: Callable[[CallContext, Message], Result],
) -> Result:
    return handle(resolve_call_context(source, host_context), message)
