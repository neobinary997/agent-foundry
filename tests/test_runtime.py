import subprocess
import sys
import unittest

from agent_foundry.runtime import Request, Result, Runtime, RuntimeRegistry, UnsupportedCapability


class Echo(Runtime):
    async def execute(self, request):
        return Result(request.prompt)


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_registered_runtime_is_callable_without_sdks(self):
        registry = RuntimeRegistry()
        registry.register("echo", Echo)
        runtime = registry.get("echo")()
        self.assertEqual(await runtime.execute(Request("demo")), Result("demo"))
        with self.assertRaises(UnsupportedCapability):
            await runtime.stream(Request("demo"), print)

    def test_import_without_sdk_packages(self):
        subprocess.run(
            [sys.executable, "-S", "-c", "import agent_foundry.runtime, agent_foundry.config"],
            check=True,
        )

    def test_no_duplicate_or_unknown_runtime(self):
        registry = RuntimeRegistry()
        registry.register("echo", Echo)
        with self.assertRaises(ValueError):
            registry.register("echo", Echo)
        with self.assertRaises(ValueError):
            registry.get("missing")

    def test_builtin_runtimes(self):
        from agent_foundry.config import builtin_runtimes
        from agent_foundry.provider import WireProtocol

        registry = builtin_runtimes()
        for name, protocol in [
            ("codex", WireProtocol.OPENAI_RESPONSES),
            ("claude", WireProtocol.ANTHROPIC_MESSAGES),
        ]:
            adapter = registry.get(name)
            self.assertIn(protocol, adapter.protocols)
            self.assertTrue(adapter(persist=True).capabilities.resume)
            self.assertTrue(adapter().capabilities.stream)

    def test_runtime_without_extension_support_rejects_config_before_execution(self):
        from agent_foundry.mcp import HttpServer
        from agent_foundry.skills import Skill

        with self.assertRaises(UnsupportedCapability):
            Echo(servers=(HttpServer("one", ("read",), "http://localhost/mcp"),))
        with self.assertRaises(UnsupportedCapability):
            Echo(skills=(Skill("demo", "text"),))
