from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from agent_foundry.framework.authorization import CallContext, PrincipalKind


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


class IdentityRejected(PermissionError):
    def __init__(self, request_id: str, reason: str) -> None:
        self.request_id = request_id
        self.reason = reason
        super().__init__(reason)


def _valid_identifier(value: object) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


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
        or not _valid_identifier(identity.principal_id)
    ):
        raise IdentityRejected(request_id, "invalid_principal")
    if not _valid_identifier(identity.scope):
        raise IdentityRejected(request_id, "invalid_scope")
    if not isinstance(identity.permissions, frozenset) or not all(
        _valid_identifier(permission) for permission in identity.permissions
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
