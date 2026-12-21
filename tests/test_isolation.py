import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.claude import ClaudeCodeRuntime
from agent_foundry.codex import CodexRuntime
from agent_foundry.isolation import Isolation
from agent_foundry.mcp import HttpServer
from agent_foundry.runtime import (
    AgentError,
    ModelProvider,
    ProtocolError,
    Request,
    UnsupportedCapability,
)
from agent_foundry.skills import Skill


def isolation(user="alice", agent="agent", session="first"):
    policy = ToolPolicy({}, {}, {})
    access = Authorization(lambda *_: policy).authorize(CallContext("user", user, "dev"), agent)
    return Isolation(access, session)


class IsolationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(os.environ, {"HOME": str(self.home), "KEY": "demo"}, clear=True)
        )
        self.codex = self.enterContext(patch("agent_foundry.codex.AsyncCodex", autospec=True))
        self.claude = self.enterContext(patch("agent_foundry.claude.query"))

    async def test_reject_implicit_personal_provider_before_launch(self):
        for adapter in (CodexRuntime, ClaudeCodeRuntime):
            with self.assertRaises(UnsupportedCapability):
                await adapter(isolation=isolation()).execute(Request("test"))
        self.codex.assert_not_called()
        self.claude.assert_not_called()

    async def test_missing_bundled_cli_never_falls_back_to_personal_installation(self):
        with patch("agent_foundry.sdk.files", return_value=self.home):
            for adapter in (CodexRuntime, ClaudeCodeRuntime):
                provider = ModelProvider(
                    "demo", "demo", "https://test.invalid", "KEY", next(iter(adapter.protocols))
                )
                with self.assertRaises(UnsupportedCapability):
                    await adapter(isolation=isolation(), provider=provider).execute(Request("test"))
        self.codex.assert_not_called()
        self.claude.assert_not_called()

    async def test_missing_session_directory_cannot_start_a_fresh_thread(self):
        self.codex.side_effect = AssertionError("missing native state")
        self.claude.side_effect = AssertionError("missing native state")
        for adapter in (CodexRuntime, ClaudeCodeRuntime):
            provider = ModelProvider(
                "demo", "demo", "https://test.invalid", "KEY", next(iter(adapter.protocols))
            )
            runtime = adapter(isolation=isolation(), provider=provider, persist=True)
            with self.assertRaisesRegex(ProtocolError, "会话目录"):
                await runtime.resume("0199a213-81c0-7800-8aa1-bbab2a035a53", Request("test"))
        self.assertFalse((self.home / ".agent-foundry").exists())

    async def test_parallel_homes_and_skills_are_private_and_temporary(self):
        for adapter in (CodexRuntime, ClaudeCodeRuntime):
            await self.check_parallel(adapter)

    async def check_parallel(self, adapter):
        seen = []
        scheduled = asyncio.Event()

        async def inspect_launch(home, prompt, env):
            self.assertNotEqual(home, self.home)
            self.assertTrue(home.is_dir())
            self.assertNotIn("private", env.values())
            seen.append((home, prompt))
            if len(seen) == 2:
                scheduled.set()
            await asyncio.wait_for(scheduled.wait(), 1)
            self.assertTrue(home.is_dir())
            raise OSError("launch failed")

        async def claude_launch(*, prompt, options):
            self.assertEqual(options.tools, [])
            await inspect_launch(Path(options.env["HOME"]), prompt, options.env)
            yield

        def codex_launch(config):
            thread = MagicMock()

            async def turn(prompt):
                self.assertIn("features.shell_tool=false", config.config_overrides)
                await inspect_launch(Path(config.env["HOME"]), prompt, config.env)

            thread.turn = turn
            client = MagicMock()
            client.__aenter__.return_value.thread_start = AsyncMock(return_value=thread)
            return client

        self.claude.side_effect = claude_launch
        self.codex.side_effect = codex_launch
        os.environ["OTHER_PROVIDER"] = "private"

        async def run(user):
            runtime = adapter(
                isolation=isolation(user),
                provider=ModelProvider(
                    "demo", "demo", "https://test.invalid", "KEY", next(iter(adapter.protocols))
                ),
                skills=(Skill(user, f"instructions for {user}"),),
            )
            with self.assertRaises(AgentError):
                await runtime.execute(Request("test"))

        await asyncio.gather(run("alice"), run("bob"))
        self.assertEqual(len({home for home, _ in seen}), 2)
        self.assertTrue(all(not home.exists() for home, _ in seen))
        self.assertCountEqual(
            [("alice" in prompt, "bob" in prompt) for _, prompt in seen],
            [(True, False), (False, True)],
        )

    async def test_persistent_directory_bound_to_session_agent_subject_and_grants(self):
        self.claude.side_effect = OSError("launch failed")
        self.codex.side_effect = OSError("launch failed")
        for adapter in (CodexRuntime, ClaudeCodeRuntime):
            await self.check_persistent(adapter)

    async def check_persistent(self, adapter):
        async def run(context, skills=()):
            runtime = adapter(
                isolation=context,
                persist=True,
                provider=ModelProvider(
                    "demo", "demo", "https://test.invalid", "KEY", next(iter(adapter.protocols))
                ),
                servers=(HttpServer("orders", ("get_order",), "https://test.invalid/mcp"),),
                skills=skills,
            )
            with self.assertRaises(AgentError):
                await runtime.execute(Request("test"))
            if adapter == ClaudeCodeRuntime:
                options = self.claude.call_args.kwargs["options"]
                self.assertEqual(options.mcp_servers, {})
                return Path(options.cwd)
            config = self.codex.call_args.args[0]
            self.assertNotIn("orders", str(config.config_overrides))
            return Path(config.cwd)

        home = await run(isolation())
        self.assertTrue(home.is_dir())
        self.assertEqual(home, await run(isolation()))
        for other in (isolation(user="bob"), isolation(agent="other"), isolation(session="second")):
            self.assertNotEqual(home, await run(other))
        self.assertNotEqual(home, await run(isolation(), (Skill("skill", "text"),)))
