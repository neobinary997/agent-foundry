import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion
from opspilot.models.openai import OpenAIModel
from opspilot.runtime.state import Context, ModelError, Task, TokenLimit


class TestOpenAIModel(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        start = datetime(2026, 12, 18, tzinfo=UTC)
        self.context = Context(
            task=Task(
                diagnosis_id="test",
                service="orders",
                objective="check",
                start=start,
                end=start + timedelta(minutes=1),
            ),
            tools={"metrics": {"type": "object"}},
        )
        self.client = Mock(spec=AsyncOpenAI)
        self.create = AsyncMock()
        self.client.with_options.return_value.chat.completions.create = self.create
        self.model = OpenAIModel(self.client, "offline")
        self.create.return_value = ChatCompletion.model_validate(
            {
                "object": "chat.completion",
                "model": "offline",
                "created": 0,
                "id": "example",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "discard me",
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "id": "c1",
                                    "function": {
                                        "name": "metrics",
                                        "arguments": '{"service":"orders"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 150, "completion_tokens": 20, "total_tokens": 170},
            }
        )

    async def test_returns_only_structured_calls_and_usage(self) -> None:
        decision = await self.model(self.context, 4096)
        (call,) = decision.calls
        self.assertEqual(
            (call.id, call.name, call.arguments), ("c1", "metrics", {"service": "orders"})
        )
        self.assertNotIn("discard me", decision.model_dump_json())
        self.assertEqual((decision.input_tokens, decision.output_tokens), (150, 20))
        assert self.create.await_args is not None
        params = self.create.await_args.kwargs
        self.assertEqual(params["tools"][0]["function"]["name"], "metrics")
        self.assertLess(params["max_completion_tokens"], 4096 - 150)

    async def test_budget_blocks_call_before_dispatch(self) -> None:
        with self.assertRaises(TokenLimit):
            await self.model(self.context, 1)
        self.create.assert_not_awaited()

    async def test_missing_usage_or_truncated_reply_never_signals_success(self) -> None:
        self.create.return_value.choices[0].finish_reason = "length"
        with self.assertRaises(ModelError):
            await self.model(self.context, 4096)
        self.create.return_value.choices[0].finish_reason = "stop"
        self.create.return_value.usage = None
        with self.assertRaises(ModelError):
            await self.model(self.context, 4096)

    async def test_normal_stop_without_tools(self) -> None:
        choice = self.create.return_value.choices[0]
        choice.finish_reason = "stop"
        choice.message.tool_calls = None
        decision = await self.model(Context(task=self.context.task, tools={}), 4096)
        self.assertEqual(decision.calls, ())

    async def test_rejected_response_still_records_provider_usage(self) -> None:
        from opspilot.runtime import Runtime, Verdict

        self.create.return_value.choices[0].finish_reason = "length"
        state = await Runtime(self.model, {}, lambda *_: Verdict(progress=False)).run(
            self.context.task
        )
        self.assertEqual(state.stop_reason, "model_unavailable")
        self.assertEqual(state.tokens_used, 170)
        self.assertEqual((state.events[0].input_tokens, state.events[0].output_tokens), (150, 20))
        self.assertNotIn("discard me", state.model_dump_json())
