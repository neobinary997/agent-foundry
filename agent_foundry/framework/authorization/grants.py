import re
from dataclasses import dataclass
from enum import StrEnum

from .context import CallContext, PrincipalKind


class InvalidGrant(ValueError):
    pass


def valid_identifier(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]+", value) is not None


class AgentAction(StrEnum):
    INVOKE = "agent.invoke"
    EDIT = "agent.edit"
    DEBUG = "agent.debug"
    READ_OWN_HISTORY = "history.read_own"


@dataclass(frozen=True, slots=True)
class GrantKey:
    principal_kind: PrincipalKind
    principal_id: str
    scope: str
    agent_id: str

    def __post_init__(self) -> None:
        if (
            not isinstance(self.principal_kind, PrincipalKind)
            or not CallContext.valid_identity_field(self.principal_id)
            or not CallContext.valid_identity_field(self.scope)
            or not valid_identifier(self.agent_id)
        ):
            raise InvalidGrant("主体、范围或 Agent 标识无效")


@dataclass(frozen=True, slots=True)
class AgentGrant:
    grant_id: str
    key: GrantKey
    actions: frozenset[AgentAction]

    def __post_init__(self) -> None:
        if not valid_identifier(self.grant_id) or not isinstance(self.key, GrantKey):
            raise InvalidGrant("授权标识无效")
        subject = self.key.principal_id
        if not subject.isprintable() or any(char in subject for char in '{}"'):
            raise InvalidGrant("授权主体标识不能包含控制字符或结构化载荷")
        validate_actions(self.actions)


def validate_actions(actions: frozenset[AgentAction]) -> None:
    if (
        not isinstance(actions, frozenset)
        or not actions
        or not all(isinstance(action, AgentAction) for action in actions)
    ):
        raise InvalidGrant("须指定有效的 Agent 授权动作")
