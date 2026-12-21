import asyncio
import hashlib
import shutil
from abc import abstractmethod
from dataclasses import astuple, dataclass, replace
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar
from uuid import UUID

from agent_foundry.gateway import authorized_servers
from agent_foundry.runtime import (
    AgentError,
    AgentTimeout,
    Capabilities,
    Event,
    EventHandler,
    ProtocolError,
    Request,
    Result,
    Runtime,
    ToolEvent,
    UnsupportedCapability,
)


class ToolEvents:
    """Track observed calls within one invocation, retaining no arguments or outputs."""

    def __init__(self, emit: EventHandler) -> None:
        self._emit = emit
        self._calls: dict[str, ToolEvent] = {}

    @property
    def count(self) -> int | None:
        return len(self._calls) or None

    def call(self, tool: ToolEvent) -> None:
        if tool.call_id not in self._calls:
            self._calls[tool.call_id] = tool
            self._emit(Event("tool_call", tool=tool))

    def result(self, call_id: str, success: bool | None) -> None:
        call = self._calls.get(call_id, ToolEvent(call_id))
        self._emit(Event("tool_result", tool=replace(call, success=success)))


@dataclass(frozen=True)
class SdkRuntime(Runtime):
    executable: str | None = None
    bundle: ClassVar[tuple[str, str]]

    def _bundled_cli(self) -> str | None:
        package, binary = self.bundle
        try:
            return shutil.which(str(files(package).joinpath(binary)))
        except ModuleNotFoundError:
            return None

    async def health_check(self) -> bool:
        if self.executable is not None:
            return self.isolation is None and shutil.which(self.executable) is not None
        return self._bundled_cli() is not None

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(
            stream=True,
            resume=self.persist,
            health_check=True,
            mcp=True,
            skills=True,
            tool_events=True,
            usage=True,
        )

    async def execute(self, request: Request) -> Result:
        return await self._run(request, None, None)

    async def stream(self, request: Request, emit: EventHandler) -> Result:
        return await self._run(request, emit, None)

    async def resume(
        self, native_session_id: str, request: Request, emit: EventHandler | None = None
    ) -> Result:
        if not self.persist:
            raise UnsupportedCapability("恢复会话需要开启 persist")
        return await self._run(request, emit, session_uuid(native_session_id))

    # 适配器转发消息和工具通知，完成与失败事件由共享层统一发送。
    @abstractmethod
    async def _invoke(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result: ...

    async def _run(
        self, request: Request, emit: EventHandler | None, session: str | None
    ) -> Result:
        notify = emit or (lambda event: None)
        try:
            result = await self._perform(request, notify, session)
        except AgentError as exc:
            notify(Event("error", str(exc)))
            raise
        notify(Event("completed", result.text, usage=result.usage))
        return result

    async def _perform(self, request: Request, notify: EventHandler, session: str | None) -> Result:
        try:
            # 调度器已设置执行期限时，SDK 层再次取消可能打断进程清理。
            managed = self.isolation is not None and self.isolation.managed_timeout
            async with asyncio.timeout(None if managed else self.timeout):
                with TemporaryDirectory() as directory:
                    result = await self._dispatch(request.prompt, notify, session, Path(directory))
        except TimeoutError:
            raise AgentTimeout("Agent 执行超时") from None
        except OSError:
            raise AgentError("Agent 运行环境异常") from None
        text = result.text.strip()
        if not text:
            raise ProtocolError("Agent 未返回有效结果")
        # 临时会话也可能收到 SDK 返回的编号，只有持久化会话才能交给调用方续用。
        thread = session_uuid(result.native_session_id) if self.persist else None
        if session and session != thread:
            raise ProtocolError("Agent 会话不匹配")
        return replace(result, text=text, native_session_id=thread)

    async def _dispatch(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result:
        if self.isolation is None:
            return await self._invoke(prompt, emit, session, cwd)
        if not self.provider or self.executable is not None:
            raise UnsupportedCapability("隔离执行需要显式供应商和内置 SDK")
        executable = self._bundled_cli()
        if not executable:
            raise UnsupportedCapability("缺少内置执行程序")
        access = self.isolation.access
        async with authorized_servers(self.servers, access) as servers:
            if self.persist:
                # 权限收窄后不能重新找到旧目录中的工具、技能和原生历史。
                identity = (
                    type(self).__name__,
                    access.agent_id,
                    access.context,
                    self.isolation.session_id,
                    self.provider,
                    self.skills,
                    tuple(astuple(server) for server in self.servers),
                    tuple((s.name, s.tools) for s in servers),
                )
                namespace = hashlib.sha256(repr(identity).encode()).hexdigest()
                cwd = Path.home() / ".agent-foundry" / "sessions" / namespace
                if session is not None:
                    if not await asyncio.to_thread(cwd.is_dir):
                        raise ProtocolError("原生会话目录缺失，无法恢复")
                else:
                    cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
            # 纯文本技能随请求提供，避免为读取技能开放任意文件读取或 shell。
            prompt = "\n\n".join([s.document for s in self.skills] + [prompt])
            runtime = replace(self, skills=(), servers=servers, executable=executable)
            return await runtime._invoke(prompt, emit, session, cwd)


def session_uuid(value: str | None) -> str:
    if not value:
        raise ProtocolError("缺少会话编号")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise ProtocolError("无效会话编号") from exc
