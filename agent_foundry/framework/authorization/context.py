from dataclasses import dataclass
from enum import StrEnum


class PrincipalKind(StrEnum):
    USER = "user"
    SERVICE = "service"


@dataclass(frozen=True, slots=True)
class CallContext:
    principal_kind: PrincipalKind
    principal_id: str
    scope: str
    permissions: frozenset[str]
    request_id: str

    @staticmethod
    def valid_identity_field(value: object) -> bool:
        return isinstance(value, str) and bool(value) and value == value.strip()
