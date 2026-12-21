import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    ServerToolResultBlock,
    ServerToolUseBlock,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from openai_codex.generated.v2_all import (
    ItemCompletedNotification,
    ItemStartedNotification,
    ThreadTokenUsageUpdatedNotification,
    TurnCompletedNotification,
)
from openai_codex.models import Notification

from agent_foundry.claude import ClaudeCodeRuntime
from agent_foundry.codex import CodexRuntime
from agent_foundry.runtime import AgentError, ProtocolError, Request, Usage

SESSION = "0199a213-81c0-7800-8aa1-bbab2a035a53"


def item(value, *, started=False):
    model = ItemStartedNotification if started else ItemCompletedNotification
    timestamp = "startedAtMs" if started else "completedAtMs"
    return Notification(
        "item/started" if started else "item/completed",
        model.model_validate({"threadId": SESSION, "turnId": "t", timestamp: 1, "item": value}),
    )


def end(status="completed"):
    return Notification(
        "turn/completed",
        TurnCompletedNotification.model_validate(
            {"threadId": SESSION, "turn": {"id": "t", "items": [], "status": status}}
        ),
    )


def answer(text="完成"):
    return item({"type": "agentMessage", "id": "i", "text": text, "phase": "final_answer"})


def final(**kwargs):
    return ResultMessage("success", 1, 1, False, 1, SESSION, result="完成", **kwargs)


async def stream(items):
    for event in items:
        yield event


class RuntimeEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_and_dynamic_calls_have_distinct_sources(self):
        dynamic = item(
            {
                "type": "dynamicToolCall",
                "id": "c",
                "arguments": {},
                "tool": "demo",
                "status": "completed",
                "success": True,
            }
        )
        blocks = [
            ServerToolUseBlock("c", "web_search", {}),
            ServerToolResultBlock("c", {"data": "private"}),
        ]
        adapters = self.adapters(
            [dynamic, answer(), end()], [AssistantMessage(blocks, "demo"), final()]
        )
        for runtime, source in zip(adapters, ("dynamic", "provider"), strict=True):
            received = []
            result = await runtime.stream(Request("任务"), received.append)
            self.assertEqual(result.tool_count, 1)
            self.assertEqual([e.tool.source for e in received if e.tool], [source, source])
            self.assertNotIn("private", repr(received))

    async def test_malformed_usage_is_a_safe_protocol_error(self):
        _, runtime = self.adapters([], [final(usage=["private"])])
        received = []
        with self.assertRaises(ProtocolError):
            await runtime.stream(Request("任务"), received.append)
        self.assertEqual(received[-1].kind, "error")
        self.assertNotIn("private", repr(received))

    def adapters(self, codex, claude):
        client = self.enterContext(patch("agent_foundry.codex.AsyncCodex", autospec=True))
        thread = MagicMock(id=SESSION)
        thread.turn = AsyncMock()
        thread.turn.return_value.stream = MagicMock(return_value=stream(codex))
        client.return_value.__aenter__.return_value.thread_start = AsyncMock(return_value=thread)
        self.enterContext(patch("agent_foundry.claude.query", return_value=stream(claude)))
        return CodexRuntime(), ClaudeCodeRuntime()

    async def test_mcp_call_and_outcome_share_provenance_without_raw_payloads(self):
        call = {
            "id": "c1",
            "type": "mcpToolCall",
            "server": "demo",
            "tool": "lookup",
            "arguments": {"key": "private"},
        }
        codex = [
            item({"type": "agentMessage", "id": "m", "text": "准备", "phase": "commentary"}),
            item(dict(call, status="inProgress"), started=True),
            item(dict(call, status="completed", result={"content": ["private"]})),
            answer(),
            end(),
        ]
        claude = [
            AssistantMessage(
                [TextBlock("准备"), ToolUseBlock("c1", "mcp__demo__lookup", {"key": "private"})],
                "demo",
            ),
            UserMessage([ToolResultBlock("c1", "private", is_error=False)]),
            AssistantMessage([TextBlock("完成")], "demo"),
            final(),
        ]
        for runtime in self.adapters(codex, claude):
            with self.subTest(runtime=runtime):
                received = []
                result = await runtime.stream(Request("任务"), received.append)
                self.assertEqual(
                    [e.kind for e in received],
                    ["started", "message", "tool_call", "tool_result", "message", "completed"],
                )
                self.assertEqual(result.text, "完成")
                self.assertEqual(received[-1].text, "完成")
                self.assertTrue(runtime.capabilities.tool_events)
                self.assertEqual(result.tool_count, 1)
                for event in received[2:4]:
                    tool = event.tool
                    self.assertEqual((tool.call_id, tool.name), ("c1", "lookup"))
                    self.assertEqual((tool.source, tool.server), ("mcp", "demo"))
                self.assertIsNone(received[2].tool.success)
                self.assertIs(received[3].tool.success, True)
                self.assertNotIn("private", repr(received))

    def usage_notice(self):
        tokens = {
            "inputTokens": 10,
            "outputTokens": 4,
            "reasoningOutputTokens": 2,
            "cachedInputTokens": 0,
            "totalTokens": 14,
        }
        return Notification(
            "thread/tokenUsage/updated",
            ThreadTokenUsageUpdatedNotification.model_validate(
                {
                    "threadId": SESSION,
                    "turnId": "t",
                    "tokenUsage": {
                        "total": tokens,
                        "last": dict(tokens, inputTokens=3, totalTokens=7),
                    },
                }
            ),
        )

    async def test_usage_is_for_this_invocation(self):
        for runtime in self.adapters(
            [self.usage_notice(), answer(), end()],
            [final(usage={"input_tokens": 10, "output_tokens": 4})],
        ):
            received = []
            result = await runtime.stream(Request("任务"), received.append)
            self.assertTrue(runtime.capabilities.usage)
            self.assertEqual((result.usage.input_tokens, result.usage.output_tokens), (10, 4))
            self.assertEqual(received[-1].usage, result.usage)

    async def test_usage_is_observable_even_if_the_turn_fails(self):
        for runtime in self.adapters(
            [self.usage_notice(), end("failed")],
            [
                final(
                    terminal_reason="aborted_tools", usage={"input_tokens": 10, "output_tokens": 4}
                )
            ],
        ):
            received = []
            with self.assertRaises(AgentError):
                await runtime.stream(Request("任务"), received.append)
            self.assertIn(Usage(10, 4), [event.usage for event in received])

    async def test_usage_and_call_count_are_not_inferred_from_text(self):
        for runtime in self.adapters([answer("工具调用 3 次"), end()], [final()]):
            result = await runtime.execute(Request("任务"))
            self.assertIsNone(result.usage)
            self.assertIsNone(result.tool_count)

    async def test_interrupted_stream_fails_with_no_completed_event(self):
        for runtime in self.adapters(
            [answer(), end("interrupted")], [final(terminal_reason="aborted_tools")]
        ):
            with self.subTest(runtime=runtime):
                received = []
                with self.assertRaises(AgentError) as error:
                    await runtime.stream(Request("任务"), received.append)
                self.assertEqual(str(error.exception), "Agent 执行中断")
                self.assertEqual(received[-1].kind, "error")
                self.assertEqual(received[-1].text, "Agent 执行中断")
                self.assertNotIn("completed", [e.kind for e in received])

    async def test_failed_native_call_does_not_decide_the_outcome_of_the_run(self):
        command = {
            "type": "commandExecution",
            "id": "t1",
            "command": "private",
            "commandActions": [],
            "cwd": "/tmp",
            "status": "declined",
        }
        for runtime in self.adapters(
            [item(command), answer(), end()],
            [
                AssistantMessage([ToolUseBlock("t1", "Skill", {})], "demo"),
                UserMessage([ToolResultBlock("t1", "private", is_error=True)]),
                final(),
            ],
        ):
            received = []
            result = await runtime.stream(Request("任务"), received.append)
            self.assertEqual(result.tool_count, 1)
            self.assertEqual(result.text, "完成")
            self.assertEqual(received[1].tool.source, "native")
            self.assertIs(received[2].tool.success, False)
            self.assertNotIn("private", repr(received))

    async def test_missing_tool_source_or_outcome_remains_unknown(self):
        _, runtime = self.adapters(
            [], [UserMessage([ToolResultBlock("unknown", "private")]), final()]
        )
        received = []
        result = await runtime.stream(Request("任务"), received.append)
        self.assertIsNone(result.tool_count)
        self.assertIsNone(received[1].tool.source)
        self.assertIsNone(received[1].tool.success)

    async def test_multiple_final_notifications_do_not_replace_an_existing_result(self):
        for runtime in self.adapters([answer(), end(), end()], [final(), final()]):
            with self.subTest(runtime=runtime):
                received = []
                with self.assertRaises(ProtocolError):
                    await runtime.stream(Request("任务"), received.append)
                self.assertEqual(received[-1].kind, "error")
                self.assertNotIn("completed", [e.kind for e in received])
