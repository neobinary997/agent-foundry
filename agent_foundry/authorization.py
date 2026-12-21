"""The caller supplies authenticated identity and grants, never message content."""

from collections.abc import Callable, Mapping, Set
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal


@dataclass(frozen=True)
class CallContext:
    kind: Literal["user", "service"]
    principal_id: str
    scope: str

    def __post_init__(self) -> None:
        if (
            self.kind not in ("user", "service")
            or not self.principal_id.strip()
            or not self.scope.strip()
        ):
            raise ValueError("需要可信的主体类型、身份与访问范围")


type Tools = Mapping[str, Set[str]]


@dataclass(frozen=True)
class ToolPolicy:
    platform: Tools
    declared: Tools
    principal: Tools

    def effective(self) -> Tools:
        return _intersection(_intersection(self.platform, self.declared), self.principal)


type ResolvePolicy = Callable[[CallContext, str], ToolPolicy | None]


def _intersection(left: Tools, right: Tools) -> Tools:
    tools = {}
    for service in left.keys() & right.keys():
        allowed = frozenset(left[service]) & right[service]
        if allowed:
            tools[service] = allowed
    return MappingProxyType(tools)


@dataclass(frozen=True)
class Access:
    context: CallContext
    agent_id: str
    _ceiling: Tools
    _current: Callable[[], Tools]

    @property
    def tools(self) -> Tools:
        return _intersection(self._ceiling, self._current())

    def restrict(self, ceiling: Tools) -> "Access":
        return replace(self, _ceiling=_intersection(self._ceiling, ceiling))

    def invoke[T, R](
        self, service: str, tool: str, handler: Callable[[CallContext, T], R], target: T
    ) -> R:
        """Trusted handlers must verify object ownership using the supplied context."""
        if tool not in self.tools.get(service, frozenset()):
            raise PermissionError("未授权的工具")
        return handler(self.context, target)


class Authorization:
    """Resolve all three grant sources together on each use. None denies Agent access."""

    def __init__(self, resolve: ResolvePolicy) -> None:
        self._resolve = resolve

    def authorize(
        self, context: CallContext, agent_id: str, *, ceiling: Tools | None = None
    ) -> Access:
        if not isinstance(context, CallContext) or not agent_id.strip():
            raise PermissionError("缺少可信调用上下文或 Agent ID")

        def current() -> Tools:
            policy = self._resolve(context, agent_id)
            if policy is None:
                raise PermissionError("无权使用该 Agent")
            return policy.effective()

        initial = current()
        if ceiling is not None:
            initial = _intersection(initial, ceiling)
        return Access(context, agent_id, initial, current)
