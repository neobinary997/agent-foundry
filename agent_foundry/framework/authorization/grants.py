import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from .context import CallContext, PrincipalKind


class InvalidGrant(ValueError):
    pass


def utc_instant(value: datetime) -> datetime:
    offset = value.utcoffset() if isinstance(value, datetime) else None
    if offset is None:
        raise InvalidGrant("授权时间必须包含时区")
    # 固定绝对时刻，避免授权和审计保留调用方的时区名称或可变偏移。
    try:
        return datetime.combine(value.date(), value.time(), UTC) - offset
    except OverflowError as error:
        raise InvalidGrant("授权时间超出有效范围") from error


def valid_identifier(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]+", value) is not None


class AgentAction(StrEnum):
    INVOKE = "agent.invoke"
    EDIT = "agent.edit"
    DEBUG = "agent.debug"
    READ_OWN_HISTORY = "history.read_own"

    def covers_all_agents(self, context: CallContext) -> bool:
        return f"{self.value}.all" in context.permissions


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
        # 查询先于授权写入，不能让后端驱动决定哪些标识可用于查询。
        try:
            self.principal_id.encode("utf-8")
            self.scope.encode("utf-8")
        except UnicodeEncodeError as error:
            raise InvalidGrant("主体或范围包含无效字符") from error


@dataclass(frozen=True, slots=True)
class AgentGrant:
    grant_id: str
    key: GrantKey
    actions: frozenset[AgentAction]
    expires_at: datetime | None = None
    revoked: bool = False

    def active_at(self, now: datetime) -> bool:
        return not self.revoked and (self.expires_at is None or utc_instant(now) < self.expires_at)

    def __post_init__(self) -> None:
        if not valid_identifier(self.grant_id) or not isinstance(self.key, GrantKey):
            raise InvalidGrant("授权标识无效")
        subject = self.key.principal_id
        if not subject.isprintable() or any(char in subject for char in '{}"'):
            raise InvalidGrant("授权主体标识不能包含控制字符或结构化载荷")
        if self.expires_at is not None:
            object.__setattr__(self, "expires_at", utc_instant(self.expires_at))
        validate_actions(self.actions)


def validate_actions(actions: frozenset[AgentAction]) -> None:
    if (
        not isinstance(actions, frozenset)
        or not actions
        or not all(isinstance(action, AgentAction) for action in actions)
    ):
        raise InvalidGrant("须指定有效的 Agent 授权动作")
