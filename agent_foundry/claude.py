import hashlib
import os
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKError,
    ResultMessage,
    TextBlock,
    query,
)
from claude_agent_sdk.types import McpServerConfig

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


class ClaudeCodeRuntime(SdkRuntime):
    protocols = frozenset({WireProtocol.ANTHROPIC_MESSAGES})

    async def health_check(self) -> bool:
        return runtime_available(self.executable, "claude_agent_sdk", "_bundled/claude")

    async def _invoke(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result:
        if self.persist:
            # Claude Code 按工作目录查找历史会话，续聊需要稳定的项目路径。
            cwd = Path.home() / ".agent-foundry" / "claude"
            if self.skills:
                # 按技能内容隔离持久化目录，避免删除技能后旧文件仍被发现。
                digest = hashlib.sha256(repr(self.skills).encode()).hexdigest()
                cwd = cwd / digest
            cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
        install_skills(self.skills, cwd / ".claude" / "skills")
        servers: dict[str, McpServerConfig] = {}
        allowed: list[str] = []
        for server in self.servers:
            if isinstance(server, StdioServer):
                # Claude 的 stdio 配置没有 cwd，显式设置相对路径的基准目录。
                servers[server.name] = {
                    "type": "stdio",
                    "command": "/usr/bin/env",
                    "args": [
                        "-i",
                        "-C",
                        str(server.cwd),
                        "PATH=" + os.pathsep.join(os.get_exec_path()),
                        server.command,
                        *server.args,
                    ],
                }
            else:
                servers[server.name] = {"type": "http", "url": server.url}
            allowed.extend(f"mcp__{server.name}__{tool}" for tool in server.tools)
        extra: dict[str, str | None] = {}
        if not self.skills:
            extra["disable-slash-commands"] = None
        if not self.persist:
            extra["no-session-persistence"] = None
        env = {}
        if self.provider:
            key = self.provider.api_key_env
            if not key or not os.environ.get(key):
                raise AgentError("自定义 Claude 供应商需要通过 api_key_env 指定已设置的环境变量")
            # bare 会关闭项目技能发现，启用技能时改用项目来源和显式名称白名单。
            if not self.skills:
                extra["bare"] = None
            env = {
                "ANTHROPIC_BASE_URL": self.provider.base_url,
                "ANTHROPIC_API_KEY": os.environ[key],
                "ANTHROPIC_AUTH_TOKEN": "",
                "CLAUDE_CODE_OAUTH_TOKEN": "",
                "CLAUDE_CODE_USE_BEDROCK": "0",
                "CLAUDE_CODE_USE_VERTEX": "0",
                "CLAUDE_CODE_USE_FOUNDRY": "0",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            }
        options = ClaudeAgentOptions(
            cwd=cwd,
            cli_path=self.executable,
            model=self.provider.model if self.provider else None,
            env=env,
            tools=["Skill"] if self.skills else [],
            skills=[s.name for s in self.skills],
            allowed_tools=allowed,
            permission_mode="dontAsk",
            mcp_servers=servers,
            strict_mcp_config=True,
            setting_sources=["project"] if self.skills else [],
            resume=session,
            extra_args=extra,
        )
        final = None
        try:
            emit(Event("started"))
            # AssistantMessage 用于实时展示，最终状态和答案以 ResultMessage 为准。
            async for message in query(prompt=prompt, options=options):
                if isinstance(message, AssistantMessage) and not message.error:
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            emit(Event("message", block.text))
                elif isinstance(message, ResultMessage):
                    final = message
        except ClaudeSDKError as exc:
            raise AgentError("Claude Code SDK 执行失败") from exc
        if final is None:
            raise ProtocolError("Claude Code 任务未完成")
        if final.is_error or final.subtype != "success":
            raise AgentError("Claude Code 任务失败")
        return Result(final.result or "", final.session_id)
