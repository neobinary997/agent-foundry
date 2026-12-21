import io
import unittest
from unittest.mock import patch

from agent_foundry.__main__ import main
from agent_foundry.codex import CodexRuntime
from agent_foundry.runtime import AgentError, Request, Result, Runtime, RuntimeRegistry


class OtherAgent(Runtime):
    async def execute(self, request):
        return Result(request.prompt)


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_replace_agent(self):
        registry = RuntimeRegistry()
        registry.register("other", OtherAgent)
        with (
            patch("sys.stdin", io.StringIO("超时")),
            patch("sys.stdout", new_callable=io.StringIO) as out,
            patch("sys.argv", ["agent_foundry", "--agent", "other", "为何慢"]),
        ):
            self.assertEqual(await main(registry=registry), 0)
            self.assertIn("问题：为何慢", out.getvalue())
            self.assertIn("现场证据：\n超时", out.getvalue())
        with self.assertRaises(AgentError):
            await OtherAgent().resume("id", Request("继续"))

    def test_protocol_selection(self):
        from agent_foundry.runtime import ModelProvider, UnsupportedCapability, WireProtocol

        class MessagesAgent(OtherAgent):
            protocols = frozenset({WireProtocol.ANTHROPIC_MESSAGES})

        provider = ModelProvider(
            "example",
            "model-b",
            "https://example.invalid",
            "TEST_MODEL_KEY",
            WireProtocol.ANTHROPIC_MESSAGES,
        )
        self.assertEqual(MessagesAgent(provider=provider).provider, provider)
        with self.assertRaises(UnsupportedCapability):
            CodexRuntime(provider=provider)

    def test_invalid_configuration(self):
        from agent_foundry.runtime import ModelProvider

        for url in [
            "https://user@example.invalid",
            "https://example.invalid/?key=x",
            "http://example.invalid",
        ]:
            with self.assertRaises(ValueError):
                ModelProvider("example", "model", url, "TEST_MODEL_KEY")
