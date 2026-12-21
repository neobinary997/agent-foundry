"""Runtime contract. Cancel a running call via its asyncio Task."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import ClassVar, Literal

from .isolation import Isolation
from .mcp import Server
from .provider import ModelProvider as ModelProvider
from .provider import WireProtocol as WireProtocol
from .skills import Skill


class AgentError(Exception):
    """Safe to display to the caller."""


class UnsupportedCapability(AgentError):
    pass


class AgentTimeout(AgentError):
    pass


class AgentInterrupted(AgentError):
    pass


class ProtocolError(AgentError):
    pass


@dataclass(frozen=True)
class Request:
    prompt: str
    message: str | None = field(default=None, kw_only=True, repr=False)

    @classmethod
    def for_agent(cls, instructions: str, message: str) -> "Request":
        return cls(instructions + "\n\n" + message, message=message)

    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("任务不能为空")


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None
    output_tokens: int | None

    def __post_init__(self) -> None:
        for value in (self.input_tokens, self.output_tokens):
            if value is not None and (type(value) is not int or value < 0):
                raise ProtocolError("无效的用量")


@dataclass(frozen=True)
class Result:
    text: str
    native_session_id: str | None = None
    usage: Usage | None = None
    tool_count: int | None = None


@dataclass(frozen=True)
class ToolEvent:
    call_id: str
    name: str | None = None
    source: Literal["mcp", "native", "dynamic", "provider"] | None = None
    server: str | None = None
    success: bool | None = None


@dataclass(frozen=True)
class Event:
    # message 可多次出现，completed 携带完整结果，展示时不要重复拼接。
    kind: Literal["started", "message", "tool_call", "tool_result", "usage", "completed", "error"]
    text: str = ""
    tool: ToolEvent | None = None
    usage: Usage | None = None


EventHandler = Callable[[Event], None]


@dataclass(frozen=True)
class Capabilities:
    stream: bool = False
    resume: bool = False
    health_check: bool = False
    mcp: bool = False
    skills: bool = False
    tool_events: bool = False
    usage: bool = False


@dataclass(frozen=True, kw_only=True)
class Runtime(ABC):
    # 同一家供应商可能提供多种接口，适配器按请求协议判断能否接入。
    provider: ModelProvider | None = None
    timeout: float = 120
    managed_timeout: bool = False
    persist: bool = False
    servers: tuple[Server, ...] = ()
    skills: tuple[Skill, ...] = ()
    isolation: Isolation | None = None
    protocols: ClassVar[frozenset[WireProtocol]] = frozenset()

    def __post_init__(self) -> None:
        if self.servers and not self.capabilities.mcp:
            raise UnsupportedCapability("当前 Runtime 不支持 MCP")
        if self.skills and not self.capabilities.skills:
            raise UnsupportedCapability("当前 Runtime 不支持 Skills")
        if self.provider and self.provider.protocol not in self.protocols:
            raise UnsupportedCapability(
                f"{type(self).__name__} 不支持 {self.provider.protocol.value} 协议"
            )

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities()

    @abstractmethod
    async def execute(self, request: Request) -> Result: ...

    async def stream(self, request: Request, emit: EventHandler) -> Result:
        """Dispatch events synchronously to a non-blocking callback."""
        raise UnsupportedCapability("当前 Runtime 不支持流式输出")

    async def resume(
        self, native_session_id: str, request: Request, emit: EventHandler | None = None
    ) -> Result:
        raise UnsupportedCapability("当前 Runtime 不支持恢复会话")

    async def health_check(self) -> bool:
        raise UnsupportedCapability("当前 Runtime 不支持健康检查")


class RuntimeRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, type[Runtime]] = {}

    def register(self, name: str, adapter: type[Runtime]) -> None:
        if not name.strip() or name in self._adapters:
            raise ValueError("Runtime 名称为空或重复")
        self._adapters[name] = adapter

    def get(self, name: str) -> type[Runtime]:
        if name not in self._adapters:
            raise ValueError("未注册的 Runtime")
        return self._adapters[name]

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._adapters)
