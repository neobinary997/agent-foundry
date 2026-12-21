import os
from collections.abc import Callable

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, StreamEvent, query


async def run(
    message: str,
    instructions: str,
    model: str,
    endpoint: str,
    native: str | None,
    retain: bool,
    emit: Callable[[str], None],
) -> tuple[str, str]:
    env = {
        "ANTHROPIC_BASE_URL": endpoint,
        "ANTHROPIC_AUTH_TOKEN": os.environ["FOUNDRY_API_KEY"],
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
    }
    options = ClaudeAgentOptions(
        model=model,
        system_prompt=instructions,
        tools=[],
        skills=[],
        setting_sources=[],
        strict_mcp_config=True,
        include_partial_messages=True,
        resume=native,
        cwd=os.getcwd(),
        extra_args={} if retain or native is not None else {"no-session-persistence": None},
        env=env,
    )
    result: ResultMessage | None = None
    chunks: list[str] = []
    async for event in query(prompt=message, options=options):
        if isinstance(event, StreamEvent):
            delta = event.event.get("delta")
            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                text = delta.get("text")
                if isinstance(text, str):
                    chunks.append(text)
                    emit(text)
        elif isinstance(event, ResultMessage):
            result = event
    if result is None or result.is_error or result.subtype != "success" or result.result is None:
        raise RuntimeError("Claude execution failed")
    if not result.session_id or (native is not None and result.session_id != native):
        raise RuntimeError("Claude session could not be resumed")
    if "".join(chunks) != result.result:
        raise RuntimeError("Claude stream and result differ")
    return result.result, result.session_id
