import asyncio
import json
import os
from contextlib import AsyncExitStack
from pathlib import Path

from openai_codex import ApprovalMode, AsyncCodex, CodexConfig, CodexError, Sandbox
from openai_codex.generated.v2_all import (
    AgentMessageThreadItem,
    CommandExecutionStatus,
    CommandExecutionThreadItem,
    DynamicToolCallThreadItem,
    ItemCompletedNotification,
    ItemStartedNotification,
    McpToolCallStatus,
    McpToolCallThreadItem,
    MessagePhase,
    ThreadTokenUsageUpdatedNotification,
    TurnCompletedNotification,
    TurnStatus,
)

from agent_foundry.isolation import isolated_env
from agent_foundry.mcp import StdioServer
from agent_foundry.runtime import (
    AgentError,
    AgentInterrupted,
    Event,
    EventHandler,
    ProtocolError,
    Result,
    ToolEvent,
    Usage,
    WireProtocol,
)
from agent_foundry.sdk import SdkRuntime, ToolEvents
from agent_foundry.skills import install_skills


class CodexRuntime(SdkRuntime):
    protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

    bundle = ("codex_cli_bin", "bin/codex")

    async def _invoke(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result:
        overrides = ["mcp_servers={}", "features.hooks=false", 'web_search="disabled"']
        if self.isolation:
            overrides.extend(
                f"features.{feature}=false"
                for feature in (
                    "shell_tool",
                    "unified_exec",
                    "view_image",
                    "shell_snapshot",
                    "apps",
                    "plugins",
                    "browser_use",
                    "computer_use",
                    "multi_agent",
                    "image_generation",
                    "skill_mcp_dependency_install",
                )
            )
        for server in self.servers:
            fields_mcp: dict[str, str | list[str]] = {"enabled_tools": list(server.tools)}
            if isinstance(server, StdioServer):
                fields_mcp.update(
                    command=server.command, args=list(server.args), cwd=str(server.cwd)
                )
            else:
                fields_mcp["url"] = server.url
            overrides.extend(
                f"mcp_servers.{server.name}.{k}={json.dumps(v, ensure_ascii=False)}"
                for k, v in fields_mcp.items()
            )
        install_skills(self.skills, cwd / ".agents" / "skills")
        model = provider_id = None
        env = {}
        if self.provider:
            model = self.provider.model
            provider_id = f"agent_foundry_{self.provider.name}"
        if self.isolation:
            env = isolated_env(cwd)
            home = cwd / "codex-home"
            home.mkdir(mode=0o700, exist_ok=True)
            env["CODEX_HOME"] = str(home)
        elif self.servers or self.skills or self.provider:
            # 扩展启用时使用独立配置目录，避免自动加载个人工具和技能。
            namespace = provider_id or "default"
            home = (
                Path.home() / ".agent-foundry" / "codex" / namespace
                if self.persist
                else cwd / "codex-home"
            )
            home.mkdir(mode=0o700, parents=True, exist_ok=True)
            env["CODEX_HOME"] = str(home)
            if self.servers or self.skills:
                env["HOME"] = str(home)
        if self.provider:
            fields = {
                "name": self.provider.name,
                "base_url": self.provider.base_url,
                "wire_api": self.provider.protocol.value,
            }
            if self.provider.api_key_env:
                key = self.provider.api_key_env
                if self.isolation:
                    if not os.environ.get(key):
                        raise AgentError("未配置指定的供应商凭据")
                    env["AGENT_FOUNDRY_PROVIDER_KEY"] = os.environ[key]
                    key = "AGENT_FOUNDRY_PROVIDER_KEY"
                fields["env_key"] = key
            # App Server 按配置项读取 TOML 值，字符串需要加引号并转义。
            overrides.extend(
                f"model_providers.{provider_id}.{field}={json.dumps(value, ensure_ascii=False)}"
                for field, value in fields.items()
            )
        config = CodexConfig(
            codex_bin=self.executable, cwd=str(cwd), env=env, config_overrides=tuple(overrides)
        )
        try:
            async with AsyncExitStack() as stack:
                sdk = AsyncCodex(config)
                try:
                    client = await stack.enter_async_context(sdk)
                except asyncio.CancelledError:
                    # 初始化会先启动子进程。进入上下文前被取消不会触发 __aexit__。
                    await sdk.close()
                    raise
                if session:
                    thread = await client.thread_resume(
                        session,
                        model=model,
                        model_provider=provider_id,
                        cwd=str(cwd),
                        sandbox=Sandbox.read_only,
                        approval_mode=ApprovalMode.deny_all,
                    )
                else:
                    thread = await client.thread_start(
                        ephemeral=not self.persist,
                        model=model,
                        model_provider=provider_id,
                        cwd=str(cwd),
                        sandbox=Sandbox.read_only,
                        approval_mode=ApprovalMode.deny_all,
                    )
                if session and session != thread.id:
                    raise ProtocolError("Codex 会话不匹配")
                turn = await thread.turn(prompt)
                emit(Event("started"))
                text = ""
                tools = ToolEvents(emit)
                usage = None
                completed = False
                async for notification in turn.stream():
                    if completed:
                        raise ProtocolError("Agent 完成后收到额外通知")
                    payload = notification.payload
                    if isinstance(payload, ItemStartedNotification | ItemCompletedNotification):
                        item = payload.item.root
                        if isinstance(item, McpToolCallThreadItem):
                            tools.call(ToolEvent(item.id, item.tool, "mcp", item.server))
                            if isinstance(payload, ItemCompletedNotification):
                                tools.result(item.id, item.status == McpToolCallStatus.completed)
                        elif isinstance(item, DynamicToolCallThreadItem):
                            tools.call(ToolEvent(item.id, item.tool, "dynamic", item.namespace))
                            if isinstance(payload, ItemCompletedNotification):
                                tools.result(item.id, item.success)
                        elif isinstance(item, CommandExecutionThreadItem):
                            tools.call(ToolEvent(item.id, "command", "native"))
                            if isinstance(payload, ItemCompletedNotification):
                                tools.result(
                                    item.id, item.status == CommandExecutionStatus.completed
                                )
                        elif isinstance(payload, ItemCompletedNotification) and isinstance(
                            item, AgentMessageThreadItem
                        ):
                            emit(Event("message", item.text))
                            # 过程说明仅供展示。兼容未标注阶段的模型，保留最后一条候选答案。
                            if item.phase in (None, MessagePhase.final_answer):
                                text = item.text
                    elif isinstance(payload, ThreadTokenUsageUpdatedNotification) and not session:
                        # total 是会话累计值。续聊缺少之前的基线，无法得到本次用量。
                        total = payload.token_usage.total
                        usage = Usage(total.input_tokens, total.output_tokens)
                        emit(Event("usage", usage=usage))
                    elif isinstance(payload, TurnCompletedNotification):
                        if payload.turn.status == TurnStatus.interrupted:
                            raise AgentInterrupted("Agent 执行中断")
                        if payload.turn.status != TurnStatus.completed:
                            raise AgentError("Agent 任务失败")
                        completed = True
                if completed:
                    return Result(text, thread.id, usage, tools.count)
                raise ProtocolError("Agent 任务未完成")
        except (CodexError, RuntimeError):
            raise AgentError("Agent SDK 执行失败") from None
