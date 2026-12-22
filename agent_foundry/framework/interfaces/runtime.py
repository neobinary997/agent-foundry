from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Protocol
from uuid import UUID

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


class UsageGranularity(StrEnum):
    CALL = "call"
    TURN = "turn"


class UsageSource(StrEnum):
    PROVIDER = "provider_response"
    RUNTIME = "runtime"


@dataclass(frozen=True, slots=True)
class UsageCost:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not self.amount.is_finite() or self.amount < 0:
            raise ValueError("费用须为非负有限数")


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """仅承载可得统计；None 表示未知。整轮汇总与逐次调用不可重复计入。"""

    source: UsageSource
    granularity: UsageGranularity
    input_tokens: int | None = None
    output_tokens: int | None = None
    call_count: int | None = None
    cost: UsageCost | None = None

    def __post_init__(self) -> None:
        if any(
            value is not None and value < 0
            for value in (self.input_tokens, self.output_tokens, self.call_count)
        ):
            raise ValueError("用量须为非负数")


class ResponseEvidence(StrEnum):
    PROVIDER_RESPONSE = "provider_response"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ModelCallResult:
    """来源记录标识由基座生成，不使用供应商原生标识。"""

    granularity: UsageGranularity
    model: str | None = None
    provider: str | None = None
    evidence: ResponseEvidence = ResponseEvidence.UNKNOWN
    source_record_id: UUID | None = None
    usage: ModelUsage | None = None

    def __post_init__(self) -> None:
        if self.usage is not None and self.usage.granularity != self.granularity:
            raise ValueError("统计粒度须与调用结果一致")


@dataclass(frozen=True, slots=True)
class Result:
    reply: str
    native_session_id: str | None = field(default=None, repr=False)
    model_calls: tuple[ModelCallResult, ...] = ()

    def __post_init__(self) -> None:
        if len(self.model_calls) != 1 and any(
            call.granularity == UsageGranularity.TURN for call in self.model_calls
        ):
            raise ValueError("整轮汇总不可与其他记录同时交付")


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
