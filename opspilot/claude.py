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

from opspilot import AgentError, Event, EventHandler, ProtocolError, Result, WireProtocol
from opspilot.sdk import SdkAgent, runtime_available


class ClaudeCodeAgent(SdkAgent):
    protocols = frozenset({WireProtocol.ANTHROPIC_MESSAGES})

    async def health_check(self) -> bool:
        return runtime_available(self.executable, "claude_agent_sdk", "_bundled/claude")

    async def _invoke(
        self, prompt: str, emit: EventHandler, session: str | None, cwd: Path
    ) -> Result:
        if self.persist:
            # Claude Code 按工作目录查找历史会话，续聊需要稳定的项目路径。
            cwd = Path.home() / ".opspilot" / "claude"
            cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
        extra: dict[str, str | None] = {"disable-slash-commands": None}
        if not self.persist:
            extra["no-session-persistence"] = None
        env = {}
        if self.provider:
            key = self.provider.api_key_env
            if not key or not os.environ.get(key):
                raise AgentError("自定义 Claude 供应商需要通过 api_key_env 指定已设置的环境变量")
            # 仅覆盖本次 SDK 调用的认证和路由，避免继承的登录状态干扰自定义供应商。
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
            tools=[],
            strict_mcp_config=True,
            setting_sources=[],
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
