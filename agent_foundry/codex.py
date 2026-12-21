import json
from pathlib import Path

from openai_codex import ApprovalMode, AsyncCodex, CodexConfig, CodexError, Sandbox
from openai_codex.generated.v2_all import (
    AgentMessageThreadItem,
    ItemCompletedNotification,
    MessagePhase,
    TurnCompletedNotification,
    TurnStatus,
)

from agent_foundry.mcp import StdioServer
from agent_foundry.runtime import (
    AgentError,
    Event,
    EventHandler,
    ProtocolError,
    Result,
    WireProtocol,
)
from agent_foundry.sdk import SdkRuntime, runtime_available
from agent_foundry.skills import install_skills


class CodexRuntime(SdkRuntime):
    protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

    async def health_check(self) -> bool:
        return runtime_available(self.executable, "codex_cli_bin", "bin/codex")

    async def _invoke(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result:
        overrides = ["mcp_servers={}", "features.hooks=false", 'web_search="disabled"']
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
        if self.servers or self.skills or self.provider:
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
                fields["env_key"] = self.provider.api_key_env
            # App Server 按配置项读取 TOML 值，字符串需要加引号并转义。
            overrides.extend(
                f"model_providers.{provider_id}.{field}={json.dumps(value, ensure_ascii=False)}"
                for field, value in fields.items()
            )
        config = CodexConfig(
            codex_bin=self.executable, cwd=str(cwd), env=env, config_overrides=tuple(overrides)
        )
        try:
            async with AsyncCodex(config) as client:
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
                completed = False
                async for notification in turn.stream():
                    payload = notification.payload
                    if isinstance(payload, ItemCompletedNotification):
                        item = payload.item.root
                        if isinstance(item, AgentMessageThreadItem):
                            emit(Event("message", item.text))
                            # 过程说明仅供展示。兼容未标注阶段的模型，保留最后一条候选答案。
                            if item.phase in (None, MessagePhase.final_answer):
                                text = item.text
                    elif isinstance(payload, TurnCompletedNotification):
                        if payload.turn.status != TurnStatus.completed:
                            raise AgentError("Codex 任务失败")
                        completed = True
                if completed:
                    return Result(text, thread.id)
                raise ProtocolError("Codex 任务未完成")
        except (CodexError, RuntimeError) as exc:
            raise AgentError("Codex SDK 执行失败") from exc
