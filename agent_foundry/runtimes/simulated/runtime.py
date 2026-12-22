import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import uuid4

from agent_foundry.framework.interfaces.runtime import (
    Event,
    ModelCallResult,
    NativeHistoryUnavailable,
    Request,
    Result,
    RuntimeCapabilities,
    RuntimeFailure,
)


@dataclass(slots=True)
class SimulationPause:
    ignore_cancellation: bool = False
    reached: asyncio.Event = field(default_factory=asyncio.Event, init=False)
    release: asyncio.Event = field(default_factory=asyncio.Event, init=False)

    async def _wait(self) -> None:
        self.reached.set()
        while not self.release.is_set():
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                if not self.ignore_cancellation:
                    raise


@dataclass(frozen=True, slots=True)
class SimulationPlan:
    chunks: tuple[str, ...] = ("合成", "回复")
    reply: str = "合成回复"
    failure: str | None = None
    pause: SimulationPause | None = None
    pause_after_events: int = 0
    model_calls: tuple[ModelCallResult, ...] = ()

    def __post_init__(self) -> None:
        if not 0 <= self.pause_after_events <= len(self.chunks):
            raise ValueError("模拟 Runtime 阻塞点必须位于事件流内或两端")


class SimulatedRuntime:
    """离线模拟适配器。请求探针可在使用合成输入的测试中启用。"""

    def __init__(
        self,
        default_plan: SimulationPlan | None = None,
        *,
        observe_request: Callable[[Request], None] | None = None,
    ) -> None:
        plan = default_plan if default_plan is not None else SimulationPlan()
        self._fallback: Callable[[], SimulationPlan] = lambda: plan
        self._observe_request = observe_request
        self._call_count = 0
        self._plans: deque[SimulationPlan] = deque()
        self._native_histories: set[tuple[str, str]] = set()
        self._recovery: tuple[str, str] | None = None
        self._archive: set[tuple[str, str]] | None = None

    def close(self) -> None:
        self._native_histories.clear()
        self._plans.clear()

    def for_turn(self) -> "SimulatedRuntime":
        # 仅保留测试控制端的观测和计划来源，历史由每个实例单独管理。
        runtime = SimulatedRuntime(observe_request=self._observe)
        runtime._fallback = self._next_plan
        # 注册实例保存可按原会话探测的历史，其他轮次不能读取这个集合。
        runtime._archive = self._native_histories
        return runtime

    def for_recovery(self, session_id: str, native_session_id: str) -> "SimulatedRuntime":
        key = (session_id, native_session_id)
        if key not in self._native_histories:
            raise NativeHistoryUnavailable("原生会话历史不可用")
        runtime = self.for_turn()
        runtime._recovery = key
        return runtime

    def _next_plan(self) -> SimulationPlan:
        return self._plans.popleft() if self._plans else self._fallback()

    def _observe(self, request: Request) -> None:
        self._call_count += 1
        if self._observe_request is not None:
            self._observe_request(request)

    @property
    def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            protocols=frozenset({"simulated"}),
            streaming=True,
            tools=False,
            skills=False,
            recovery=True,
        )

    @property
    def call_count(self) -> int:
        return self._call_count

    def enqueue(self, plan: SimulationPlan) -> None:
        """为下一次调用单独设置模拟行为。"""
        self._plans.append(plan)

    def set_native_history(self, session_id: str, native_session_id: str, available: bool) -> None:
        key = (session_id, native_session_id)
        if available:
            self._native_histories.add(key)
            if self._archive is not None:
                self._archive.add(key)
        else:
            self._native_histories.discard(key)
            if self._archive is not None:
                self._archive.discard(key)

    async def has_native_history(self, session_id: str, native_session_id: str) -> bool:
        key = (session_id, native_session_id)
        if self._recovery is not None:
            return key == self._recovery and self._archive is not None and key in self._archive
        return key in self._native_histories

    async def execute(self, request: Request, emit: Callable[[Event], Awaitable[None]]) -> Result:
        native_session_id = request.native_session_id
        if self._recovery is not None and native_session_id is None:
            raise NativeHistoryUnavailable("追问须指定原生会话")
        if native_session_id is not None and (
            not request.retain_native_history
            or not await self.has_native_history(request.session_id, native_session_id)
        ):
            raise NativeHistoryUnavailable("原生会话历史不可用")

        self._observe(request)
        plan = self._next_plan()
        pause = plan.pause
        for count, chunk in enumerate(plan.chunks):
            if pause is not None and count == plan.pause_after_events:
                await pause._wait()
            await emit(Event(text=chunk))
        if pause is not None and plan.pause_after_events == len(plan.chunks):
            await pause._wait()
        if plan.failure is not None:
            raise RuntimeFailure(plan.failure)

        if request.retain_native_history and native_session_id is None:
            native_session_id = uuid4().hex
            self.set_native_history(request.session_id, native_session_id, available=True)
        return Result(
            reply=plan.reply, native_session_id=native_session_id, model_calls=plan.model_calls
        )
