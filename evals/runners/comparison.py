"""Single-snapshot comparison. Answers and scoring stay outside the runner."""

import asyncio
import json
from dataclasses import dataclass
from time import monotonic
from typing import Literal

from openai import OpenAIError
from opspilot.agent.investigator import fallback, investigate
from opspilot.evidence.models import LockedReport, Replay, Report
from opspilot.models.openai import OpenAIModel
from opspilot.reports.render import Proposal
from opspilot.runtime import Context, Decision, Limits, ModelError, TokenLimit
from opspilot.runtime.state import DEFAULT_LIMITS


@dataclass(frozen=True)
class TrialResult:
    report: Report
    input_tokens: int | None
    output_tokens: int | None
    fallback: bool


async def fixed(ctx: Context, tokens: int) -> Decision:
    return Decision(calls=fallback(ctx), input_tokens=0, output_tokens=0)


async def run_trial(
    pair: Replay,
    *,
    arm: Literal["A", "B"],
    diagnosis_id: str,
    model: OpenAIModel | None,
    limits: Limits = DEFAULT_LIMITS,
) -> TrialResult:
    if arm not in ("A", "B") or (arm == "B" and model is None):
        raise ValueError("expected A or B with a planning model")
    deadline = monotonic() + min(limits.seconds, limits.deadline_seconds)
    inputs = outputs = 0
    unknown = False

    async def plan(ctx: Context, tokens: int) -> Decision:
        nonlocal inputs, outputs, unknown
        assert model is not None
        try:
            decision = await model(ctx, tokens)
        except ModelError as exc:
            if exc.usage is not None:
                inputs += exc.usage[0]
                outputs += exc.usage[1]
            elif not isinstance(exc, TokenLimit):
                unknown = True
            raise
        except (TimeoutError, asyncio.CancelledError):
            unknown = True
            raise
        inputs += decision.input_tokens
        outputs += decision.output_tokens
        return decision

    def can_generate() -> bool:
        return (
            model is not None
            and not unknown
            and inputs + outputs < limits.tokens
            and monotonic() < deadline
        )

    async def propose(locked: LockedReport, feedback: str | None) -> object:
        nonlocal inputs, outputs, unknown
        assert model is not None
        instructions = (
            "按顺序为每条判断选择一条已有证据和一个允许动作，只返回符合以下结构的 JSON。"
            + json.dumps(Proposal.model_json_schema())
            + (feedback or "")
        )
        payload = locked.model_dump_json()
        remaining = limits.tokens - inputs - outputs
        cap = remaining - len(payload.encode()) - len(instructions.encode()) - 128
        if cap <= 0:
            raise TokenLimit("insufficient summary budget")
        try:
            async with asyncio.timeout(deadline - monotonic()):
                reply = await model.client.chat.completions.create(
                    model=model.model,
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": payload},
                    ],
                    max_completion_tokens=cap,
                )
        except (OpenAIError, TimeoutError) as exc:
            unknown = True
            raise ModelError("summary unavailable") from exc
        if reply.usage is None:
            unknown = True
            raise ModelError("missing summary usage")
        inputs += reply.usage.prompt_tokens
        outputs += reply.usage.completion_tokens
        if inputs + outputs > limits.tokens or not reply.choices:
            raise ModelError("unusable summary")
        choice = reply.choices[0]
        if choice.finish_reason != "stop" or choice.message.refusal:
            raise ModelError("incomplete summary")
        try:
            return json.loads(choice.message.content or "")
        except ValueError:
            return None

    report = await investigate(
        pair,
        diagnosis_id=diagnosis_id,
        model=fixed if arm == "A" else plan,
        limits=limits,
        propose=propose,
        can_generate=can_generate,
    )
    degraded = any(e.kind == "fallback" for e in report.trace) or (
        bool(report.findings) and report.used_template
    )
    return TrialResult(report, None if unknown else inputs, None if unknown else outputs, degraded)
