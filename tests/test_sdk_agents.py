import asyncio
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from claude_agent_sdk import AssistantMessage, ClaudeSDKError, ResultMessage, TextBlock
from openai_codex import ApprovalMode, CodexError, Sandbox
from openai_codex.generated.v2_all import ItemCompletedNotification, TurnCompletedNotification
from openai_codex.models import Notification

from agent_foundry.claude import ClaudeCodeRuntime
from agent_foundry.codex import CodexRuntime
from agent_foundry.runtime import (
    AgentError,
    AgentTimeout,
    ModelProvider,
    ProtocolError,
    Request,
    Result,
    UnsupportedCapability,
    WireProtocol,
)

SESSION = "0199a213-81c0-7800-8aa1-bbab2a035a53"
TASK = Request("任务")


async def events(status="completed"):
    yield Notification(
        "item/completed",
        ItemCompletedNotification.model_validate(
            {
                "threadId": SESSION,
                "turnId": "t",
                "completedAtMs": 1,
                "item": {"type": "agentMessage", "id": "i", "text": "回答"},
            }
        ),
    )
    if status:
        yield Notification(
            "turn/completed",
            TurnCompletedNotification.model_validate(
                {"threadId": SESSION, "turn": {"id": "t", "items": [], "status": status}}
            ),
        )


async def messages(*, prompt, options):
    yield AssistantMessage([TextBlock("回答")], "example")
    yield ResultMessage("success", 1, 1, False, 1, SESSION, result="回答")


class SdkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(os.environ, {"HOME": tmp, "TEST_KEY": "synthetic"}, clear=True)
        )
        self.codex = self.enterContext(patch("agent_foundry.codex.AsyncCodex", autospec=True))
        self.client = self.codex.return_value.__aenter__.return_value
        self.thread = MagicMock(id=SESSION)
        self.turn = MagicMock()
        self.turn.stream.side_effect = events
        self.thread.turn = AsyncMock(return_value=self.turn)
        self.client.thread_start = AsyncMock(return_value=self.thread)
        self.client.thread_resume = AsyncMock(return_value=self.thread)
        self.query = self.enterContext(patch("agent_foundry.claude.query", side_effect=messages))

    async def test_defaults(self):
        for agent in (CodexRuntime(), ClaudeCodeRuntime()):
            received = []
            self.assertEqual(await agent.stream(TASK, received.append), Result("回答"))
            self.assertEqual([e.kind for e in received], ["started", "message", "completed"])
            with self.assertRaises(UnsupportedCapability):
                await agent.resume(SESSION, TASK)
        args = self.client.thread_start.call_args.kwargs
        self.assertTrue(args["ephemeral"])
        self.assertEqual(args["sandbox"], Sandbox.read_only)
        self.assertEqual(args["approval_mode"], ApprovalMode.deny_all)
        self.thread.turn.assert_awaited_once_with(TASK.prompt)
        options = self.query.call_args.kwargs["options"]
        self.assertIn("no-session-persistence", options.extra_args)
        self.assertEqual(options.tools, [])
        self.assertFalse(options.env)

    async def test_codex_provider(self):
        agent = CodexRuntime(
            provider=ModelProvider("demo", "model-a", "https://example.invalid", "TEST_KEY"),
            persist=True,
        )
        self.assertEqual(await agent.execute(TASK), Result("回答", SESSION))
        self.assertEqual(await agent.resume(SESSION, TASK), Result("回答", SESSION))
        for call in [self.client.thread_start, self.client.thread_resume]:
            self.assertEqual(call.call_args.kwargs["model"], "model-a")
            self.assertEqual(call.call_args.kwargs["model_provider"], "agent_foundry_demo")
        self.assertEqual(self.client.thread_resume.call_args.args, (SESSION,))
        config = self.codex.call_args.args[0]
        for field, value in [
            ("env_key", "TEST_KEY"),
            ("wire_api", "responses"),
            ("base_url", "https://example.invalid"),
        ]:
            self.assertIn(
                f'model_providers.agent_foundry_demo.{field}="{value}"', config.config_overrides
            )
        self.assertNotIn("synthetic", str(config))

    async def test_claude_provider(self):
        provider = ModelProvider(
            "demo",
            "model-b",
            "https://example.invalid",
            "TEST_KEY",
            WireProtocol.ANTHROPIC_MESSAGES,
        )
        agent = ClaudeCodeRuntime(provider=provider, persist=True)
        self.assertEqual(await agent.execute(TASK), Result("回答", SESSION))
        self.assertEqual(await agent.resume(SESSION, TASK), Result("回答", SESSION))
        options = self.query.call_args.kwargs["options"]
        self.assertEqual(options.resume, SESSION)
        self.assertEqual(options.model, "model-b")
        self.assertEqual(options.env["ANTHROPIC_BASE_URL"], provider.base_url)
        self.assertEqual(options.env["ANTHROPIC_API_KEY"], "synthetic")
        self.assertNotIn("ANTHROPIC_API_KEY", os.environ)
        del os.environ["TEST_KEY"]
        with self.assertRaises(AgentError):
            await agent.execute(TASK)

    async def test_session_boundaries(self):
        for agent in (CodexRuntime(persist=True), ClaudeCodeRuntime(persist=True)):
            for value in ["--last", "00000000-0000-0000-0000-000000000000"]:
                with self.assertRaises(ProtocolError):
                    await agent.resume(value, TASK)

    async def test_sdk_errors(self):
        self.client.thread_start.side_effect = CodexError("private")
        self.query.side_effect = ClaudeSDKError("private")
        for agent in [CodexRuntime(), ClaudeCodeRuntime()]:
            with self.assertRaises(AgentError) as caught:
                await agent.execute(TASK)
            self.assertNotIn("private", str(caught.exception))

    async def test_failed_or_truncated_turn(self):
        for status in ("failed", None):
            self.turn.stream.side_effect = lambda status=status: events(status)
            with self.assertRaises(AgentError):
                await CodexRuntime().execute(TASK)

    async def test_cancel_and_timeout(self):
        ready = asyncio.Event()

        async def block(*args, **kwargs):
            ready.set()
            await asyncio.Event().wait()

        self.thread.turn.side_effect = block
        task = asyncio.create_task(CodexRuntime().execute(TASK))
        await asyncio.wait_for(ready.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.codex.return_value.__aexit__.assert_awaited_once()
        with self.assertRaises(AgentTimeout):
            await CodexRuntime(timeout=0.05).execute(TASK)

    async def test_cancel_during_codex_initialization_closes_the_started_client(self):
        started = asyncio.Event()

        async def initialize(*args):
            started.set()
            await asyncio.Event().wait()

        sdk = self.codex.return_value
        sdk.__aenter__.side_effect = initialize
        task = asyncio.create_task(CodexRuntime().execute(TASK))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        sdk.close.assert_awaited_once()
        self.client.thread_start.assert_not_awaited()

    async def test_health(self):
        for cls in (ClaudeCodeRuntime, CodexRuntime):
            self.assertTrue(await cls().health_check())
            self.assertFalse(await cls(executable="/missing/agent_foundry").health_check())

    async def test_claude_failed_or_truncated_turn(self):
        async def failed(*, prompt, options):
            yield ResultMessage("error", 1, 1, True, 1, SESSION, result="private")

        async def truncated(*, prompt, options):
            yield AssistantMessage([TextBlock("partial")], "demo")

        for stream in (failed, truncated):
            self.query.side_effect = stream
            with self.assertRaises(AgentError) as caught:
                await ClaudeCodeRuntime().execute(TASK)
            self.assertNotIn("private", str(caught.exception))

    async def test_empty_final_result_is_rejected(self):
        async def empty(*, prompt, options):
            yield ResultMessage("success", 1, 1, False, 1, SESSION, result="   ")

        self.query.side_effect = empty
        with self.assertRaises(ProtocolError):
            await ClaudeCodeRuntime().execute(TASK)
