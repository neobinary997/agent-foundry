"""Provider-independent agent contract. Cancel a running call via its asyncio Task."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import ClassVar, Literal

from .provider import ModelProvider as ModelProvider
from .provider import WireProtocol as WireProtocol


class AgentError(Exception):
    """Safe to display to the caller."""


class UnsupportedCapability(AgentError):
    pass


class AgentTimeout(AgentError):
    pass


class ProtocolError(AgentError):
    pass


@dataclass(frozen=True)
class Request:
    prompt: str

    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("任务不能为空")


@dataclass(frozen=True)
class Result:
    text: str
    session_id: str | None = None


@dataclass(frozen=True)
class Event:
    # message 可多次出现，completed 携带完整结果，展示时不要重复拼接。
    kind: Literal["started", "message", "completed"]
    text: str = ""


EventHandler = Callable[[Event], None]


@dataclass(frozen=True)
class Capabilities:
    stream: bool = False
    resume: bool = False
    health_check: bool = False


@dataclass(frozen=True, kw_only=True)
class Agent(ABC):
    # 同一家供应商可能提供多种接口，适配器按请求协议判断能否接入。
    provider: ModelProvider | None = None
    protocols: ClassVar[frozenset[WireProtocol]] = frozenset()

    def __post_init__(self) -> None:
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
        raise UnsupportedCapability("当前 Agent 不支持流式输出")

    async def resume(
        self, session_id: str, request: Request, emit: EventHandler | None = None
    ) -> Result:
        raise UnsupportedCapability("当前 Agent 不支持恢复会话")

    async def health_check(self) -> bool:
        raise UnsupportedCapability("当前 Agent 不支持健康检查")
