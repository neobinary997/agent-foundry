import os
from collections.abc import Callable
from typing import TypedDict

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, StreamEvent, query


class TurnEvidence(TypedDict):
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    response: bool


async def run(
    message: str,
    instructions: str,
    model: str,
    endpoint: str,
    native: str | None,
    retain: bool,
    emit: Callable[[str], None],
) -> tuple[str, str, TurnEvidence | None]:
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
    models: set[str] = set()
    response_seen = False
    input_presence: list[bool] = []
    output_presence: list[bool] = []
    unknown_model = False

    def has_tokens(value: object, key: str) -> bool:
        if not isinstance(value, dict):
            return False
        count = value.get(key)
        return type(count) is int and count >= 0

    async for event in query(prompt=message, options=options):
        if isinstance(event, StreamEvent):
            if event.event.get("type") == "message_start":
                message_data = event.event.get("message")
                if isinstance(message_data, dict) and message_data.get("role") == "assistant":
                    response_seen = True
                    actual_model = message_data.get("model")
                    if isinstance(actual_model, str) and actual_model:
                        models.add(actual_model)
                    else:
                        unknown_model = True
                    input_presence.append(has_tokens(message_data.get("usage"), "input_tokens"))
                    output_presence.append(False)
            if event.event.get("type") == "message_delta" and output_presence:
                output_presence[-1] = has_tokens(event.event.get("usage"), "output_tokens")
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
    usage = result.usage or {}

    def tokens(key: str) -> int | None:
        value = usage.get(key)
        return value if type(value) is int and value >= 0 else None

    evidence: TurnEvidence = {
        "model": next(iter(models)) if len(models) == 1 and not unknown_model else None,
        "input_tokens": tokens("input_tokens") if input_presence and all(input_presence) else None,
        "output_tokens": tokens("output_tokens")
        if output_presence and all(output_presence)
        else None,
        "response": response_seen,
    }
    return result.result, result.session_id, evidence
