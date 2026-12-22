from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .resources import ProviderConfig


@dataclass(frozen=True, slots=True)
class RuntimeCapabilities:
    protocols: frozenset[str]
    streaming: bool
    tools: bool
    skills: bool
    recovery: bool


@dataclass(frozen=True, slots=True)
class Request:
    request_id: str
    run_id: str
    session_id: str
    message: str
    instructions: str
    agent_revision: str
    application_revision: str
    provider_revision: str
    configuration_fingerprint: str
    workdir: Path
    provider: ProviderConfig = field(repr=False)
    retain_native_history: bool = False
    native_session_id: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Event:
    """引擎送出的增量，由基座负责记录顺序和执行状态。"""

    text: str


@dataclass(frozen=True, slots=True)
class Result:
    reply: str
    native_session_id: str | None = field(default=None, repr=False)


class RuntimeFailure(RuntimeError):
    """适配器报告的执行失败。"""


class ProviderUnavailable(RuntimeFailure):
    """部署未授权选定的服务配置，尚未调用模型。"""


class NativeHistoryUnavailable(RuntimeFailure):
    """原映射的引擎历史不可访问。"""


class Runtime(Protocol):
    def close(self) -> None:
        """释放当前应用持有的引擎资源与临时历史。"""
        ...

    def for_turn(self) -> "Runtime":
        """创建本轮专用的适配器，不继承其他轮次的原生历史。"""
        ...

    def for_recovery(self, session_id: str, native_session_id: str) -> "Runtime":
        """按已授权的映射创建专用实例，历史缺失时抛出 NativeHistoryUnavailable。"""
        ...

    @property
    def capabilities(self) -> RuntimeCapabilities: ...

    async def execute(self, request: Request, emit: Callable[[Event], Awaitable[None]]) -> Result:
        """按顺序等待各次事件交付，再返回结果或报告失败。"""
        ...

    async def has_native_history(self, session_id: str, native_session_id: str) -> bool:
        """探测原生历史的可用性。基座另行核对映射与授权。"""
        ...
