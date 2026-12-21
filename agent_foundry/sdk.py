import asyncio
import shutil
from abc import abstractmethod
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from agent_foundry import (
    Agent,
    AgentError,
    AgentTimeout,
    Capabilities,
    Event,
    EventHandler,
    ProtocolError,
    Request,
    Result,
    UnsupportedCapability,
)
from agent_foundry.mcp import Server
from agent_foundry.skills import Skill


@dataclass(frozen=True)
class SdkAgent(Agent):
    executable: str | None = None
    timeout: float = 120
    persist: bool = False
    servers: tuple[Server, ...] = ()
    skills: tuple[Skill, ...] = ()

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(stream=True, resume=self.persist, health_check=True)

    async def execute(self, request: Request) -> Result:
        return await self._run(request, None, None)

    async def stream(self, request: Request, emit: EventHandler) -> Result:
        return await self._run(request, emit, None)

    async def resume(
        self, session_id: str, request: Request, emit: EventHandler | None = None
    ) -> Result:
        if not self.persist:
            raise UnsupportedCapability("恢复会话需要开启 persist")
        return await self._run(request, emit, session_uuid(session_id))

    # 适配器负责启动 SDK 并转发 started 和 message，完成事件由共享层统一发送。
    @abstractmethod
    async def _invoke(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result: ...

    async def _run(
        self, request: Request, emit: EventHandler | None, session: str | None
    ) -> Result:
        notify = emit or (lambda event: None)
        try:
            async with asyncio.timeout(self.timeout):
                with TemporaryDirectory() as directory:
                    result = await self._invoke(request.prompt, notify, session, Path(directory))
        except TimeoutError as exc:
            raise AgentTimeout("Agent 执行超时") from exc
        except OSError as exc:
            raise AgentError("Agent 运行环境异常") from exc
        text = result.text.strip()
        if not text:
            raise ProtocolError("Agent 未返回有效结果")
        # 临时会话也可能收到 SDK 返回的编号，只有持久化会话才能交给调用方续用。
        thread = session_uuid(result.session_id) if self.persist else None
        if session and session != thread:
            raise ProtocolError("Agent 会话不匹配")
        notify(Event("completed", text))
        return Result(text, thread)


def session_uuid(value: str | None) -> str:
    if not value:
        raise ProtocolError("缺少会话编号")
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise ProtocolError("无效会话编号") from exc


def runtime_available(executable: str | None, package: str, binary: str) -> bool:
    # 本地检查只确认能找到可执行文件，无法验证登录状态或模型服务是否可用。
    if executable is not None:
        return shutil.which(executable) is not None
    return shutil.which(str(files(package).joinpath(binary))) is not None
