import json
import os
from collections.abc import Callable

from openai_codex import ApprovalMode, AsyncCodex, CodexConfig, Sandbox
from openai_codex.generated.v2_all import (
    AgentMessageDeltaNotification,
    AgentMessageThreadItem,
    ItemCompletedNotification,
    MessagePhase,
    TurnCompletedNotification,
    TurnStatus,
)


async def run(
    message: str,
    instructions: str,
    model: str,
    endpoint: str,
    native: str | None,
    retain: bool,
    emit: Callable[[str], None],
) -> tuple[str, str]:
    provider = "foundry"
    config = CodexConfig(
        config_overrides=(
            f"model_provider={json.dumps(provider)}",
            f'model_providers.{provider}={{name="Foundry",base_url={json.dumps(endpoint)},wire_api="responses",env_key="FOUNDRY_API_KEY",request_max_retries=0,stream_max_retries=0}}',
            "features.shell_tool=false",
            "features.view_image=false",
            "features.goals=false",
            "features.unified_exec=false",
            "features.apps=false",
            "features.multi_agent=false",
            "features.browser_use=false",
            "features.computer_use=false",
            "features.skip_host_skill_discovery=true",
            "skills.bundled.enabled=false",
            'web_search="disabled"',
        ),
        cwd=os.getcwd(),
    )
    async with AsyncCodex(config) as codex:
        if native is None:
            thread = await codex.thread_start(
                approval_mode=ApprovalMode.deny_all,
                base_instructions=instructions,
                model=model,
                model_provider=provider,
                sandbox=Sandbox.read_only,
                ephemeral=not retain,
                cwd=os.getcwd(),
            )
        else:
            thread = await codex.thread_resume(
                native,
                approval_mode=ApprovalMode.deny_all,
                base_instructions=instructions,
                model=model,
                model_provider=provider,
                sandbox=Sandbox.read_only,
                cwd=os.getcwd(),
            )
            if thread.id != native:
                raise RuntimeError("Resumed thread ID differs")
        turn = await thread.turn(message)
        final = None
        unphased = None
        completed = False
        async for event in turn.stream():
            payload = event.payload
            if isinstance(payload, AgentMessageDeltaNotification):
                emit(payload.delta)
            elif isinstance(payload, ItemCompletedNotification):
                item = payload.item.root
                if isinstance(item, AgentMessageThreadItem):
                    if item.phase == MessagePhase.final_answer:
                        final = item.text
                    elif item.phase is None:
                        unphased = item.text
            elif isinstance(payload, TurnCompletedNotification):
                if payload.turn.status != TurnStatus.completed:
                    raise RuntimeError(
                        payload.turn.error.message if payload.turn.error else "Codex turn failed"
                    )
                completed = True
        reply = final if final is not None else unphased
        if not completed or not reply:
            raise RuntimeError("Codex returned no completed response")
        return reply, thread.id
