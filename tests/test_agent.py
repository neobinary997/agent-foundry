import unittest

from agent_foundry.codex import CodexRuntime
from agent_foundry.runtime import AgentError, Request, Result, Runtime


class OtherRuntime(Runtime):
    async def execute(self, request):
        return Result(request.prompt)


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_without_session_support(self):
        with self.assertRaises(AgentError):
            await OtherRuntime().resume("id", Request("继续"))

    def test_protocol_selection(self):
        from agent_foundry.runtime import ModelProvider, UnsupportedCapability, WireProtocol

        class MessagesRuntime(OtherRuntime):
            protocols = frozenset({WireProtocol.ANTHROPIC_MESSAGES})

        provider = ModelProvider(
            "example",
            "model-b",
            "https://example.invalid",
            "TEST_MODEL_KEY",
            WireProtocol.ANTHROPIC_MESSAGES,
        )
        self.assertEqual(MessagesRuntime(provider=provider).provider, provider)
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
