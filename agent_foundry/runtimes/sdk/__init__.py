import asyncio
import json
import os
import signal
import sys
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from agent_foundry.framework.interfaces.runtime import (
    Event,
    ModelCallResult,
    ModelUsage,
    NativeHistoryUnavailable,
    ProviderUnavailable,
    Request,
    ResponseEvidence,
    Result,
    RuntimeCapabilities,
    RuntimeFailure,
    UsageGranularity,
    UsageSource,
)

_PACKAGE_ROOT = str(Path(__file__).resolve().parents[3])
_PROTOCOLS = {"codex": "responses", "claude": "anthropic_messages"}
type HistoryKey = tuple[str, str]
type Histories = dict[HistoryKey, TemporaryDirectory[str]]


class SDKRuntime:
    """应用持有历史目录，每个执行实例只可访问获准的一个映射。"""

    def __init__(self, engine: str, credentials: Mapping[str, str]) -> None:
        self._engine = engine
        self._credentials = dict(credentials)
        self._archive: Histories = {}
        self._history: HistoryKey | None = None
        self._root = True

    @property
    def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            frozenset({_PROTOCOLS[self._engine]}),
            streaming=True,
            tools=False,
            skills=False,
            recovery=True,
        )

    def close(self) -> None:
        if self._root:
            while self._archive:
                self._archive.popitem()[1].cleanup()

    def for_turn(self) -> "SDKRuntime":
        turn = SDKRuntime(self._engine, self._credentials)
        turn._archive = self._archive
        turn._root = False
        return turn

    def for_recovery(self, session_id: str, native_session_id: str) -> "SDKRuntime":
        key = (session_id, native_session_id)
        if key not in self._archive:
            raise NativeHistoryUnavailable("原生历史不可用")
        turn = self.for_turn()
        turn._history = key
        return turn

    async def has_native_history(self, session_id: str, native_session_id: str) -> bool:
        key = (session_id, native_session_id)
        directory = self._archive.get(key)
        return (
            self._history == key
            and directory is not None
            and await asyncio.to_thread(Path(directory.name).is_dir)
        )

    async def execute(self, request: Request, emit: Callable[[Event], Awaitable[None]]) -> Result:
        config = request.provider
        url = urlsplit(config.endpoint)
        if (
            config.protocol not in self.capabilities.protocols
            or self._credentials.get(config.endpoint) != config.credential_ref
            or not config.credential_ref.startswith("env:")
            or (
                url.scheme != "https"
                and not (url.scheme == "http" and url.hostname in {"127.0.0.1", "::1"})
            )
        ):
            raise ProviderUnavailable("模型服务未获准使用此凭据或协议")
        credential = os.environ.get(config.credential_ref.removeprefix("env:"))
        if not credential:
            raise ProviderUnavailable("模型服务凭据不可用")
        if request.native_session_id is not None:
            if not request.retain_native_history or not await self.has_native_history(
                request.session_id, request.native_session_id
            ):
                raise NativeHistoryUnavailable("原生历史不可用")
            home = self._archive.pop((request.session_id, request.native_session_id))
        elif self._history is not None:
            raise NativeHistoryUnavailable("恢复请求缺少原生会话")
        else:
            home = TemporaryDirectory(prefix="foundry-sdk-")
        saved = False
        try:
            result = await self._invoke(request, emit, Path(home.name), credential)
            if request.retain_native_history and result.native_session_id:
                self._history = (request.session_id, result.native_session_id)
                self._archive[self._history] = home
                saved = True
            return result
        finally:
            if not saved:
                home.cleanup()

    async def _invoke(
        self,
        request: Request,
        emit: Callable[[Event], Awaitable[None]],
        home: Path,
        credential: str,
    ) -> Result:
        config = request.provider
        payload = json.dumps(
            {
                "message": request.message,
                "instructions": request.instructions,
                "model": config.model,
                "endpoint": config.endpoint,
                "native": request.native_session_id,
                "retain": request.retain_native_history,
            }
        ).encode()
        env = {
            "PATH": os.defpath,
            "HOME": str(home),
            "TMPDIR": str(home),
            "CODEX_HOME": str(home / "codex"),
            "CLAUDE_CONFIG_DIR": str(home / "claude"),
            "FOUNDRY_API_KEY": credential,
            "PYTHONPATH": _PACKAGE_ROOT,
        }
        await asyncio.to_thread((home / "codex").mkdir, exist_ok=True)
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-sP",
            "-m",
            "agent_foundry.runtimes.sdk.worker",
            self._engine,
            env=env,
            cwd=request.workdir,
            start_new_session=True,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024 * 1024,
        )
        assert process.stdin and process.stdout
        result = None
        try:
            process.stdin.write(payload)
            await process.stdin.drain()
            process.stdin.close()
            async for line in process.stdout:
                record = json.loads(line)
                if result is not None:
                    raise RuntimeFailure("SDK 终态后仍有输出")
                if "delta" in record:
                    await emit(Event(record["delta"]))
                else:
                    evidence = record.get("evidence")
                    calls: tuple[ModelCallResult, ...] = ()
                    if evidence is not None:
                        usage = None
                        if (
                            evidence["input_tokens"] is not None
                            or evidence["output_tokens"] is not None
                        ):
                            usage = ModelUsage(
                                UsageSource.PROVIDER,
                                UsageGranularity.TURN,
                                input_tokens=evidence["input_tokens"],
                                output_tokens=evidence["output_tokens"],
                            )
                        calls = (
                            ModelCallResult(
                                UsageGranularity.TURN,
                                model=evidence["model"],
                                evidence=ResponseEvidence.PROVIDER_RESPONSE
                                if evidence["response"]
                                else ResponseEvidence.UNKNOWN,
                                usage=usage,
                            ),
                        )
                    result = Result(
                        record["reply"],
                        record["native"] if request.retain_native_history else None,
                        calls,
                    )
            if await process.wait() != 0 or result is None:
                raise RuntimeFailure("SDK 执行失败")
            return result
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
