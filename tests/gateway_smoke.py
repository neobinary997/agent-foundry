"""Explicit loopback tests for revocation after discovery."""

import asyncio
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from mcp import Client, MCPError

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.codex import CodexRuntime
from agent_foundry.gateway import authorized_servers
from agent_foundry.isolation import Isolation
from agent_foundry.mcp import StdioServer
from agent_foundry.runtime import AgentError, ModelProvider, Request


class GatewaySmoke(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.grants = {"pool": {"pool_snapshot"}}
        auth = Authorization(lambda *_: ToolPolicy(self.grants, self.grants, self.grants))
        self.access = auth.authorize(CallContext("user", "alice", "room"), "example")
        self.log = Path(self.enterContext(tempfile.TemporaryDirectory())) / "received"
        self.log.touch()
        self.service = StdioServer(
            "pool",
            ("pool_snapshot",),
            sys.executable,
            ("demo_mcp.py", str(self.log)),
            Path(__file__).parent,
        )

    async def test_revocation_applies_between_discovery_and_call(self):
        async with (
            authorized_servers((self.service,), self.access) as servers,
            Client(servers[0].url, mode="legacy") as client,
        ):
            self.assertEqual([t.name for t in (await client.list_tools()).tools], ["pool_snapshot"])
            self.grants.clear()
            with self.assertRaises(MCPError):
                await client.call_tool("pool_snapshot", {})
            self.assertEqual(self.log.read_text(), "")
            self.assertEqual((await client.list_tools(cache_mode="refresh")).tools, [])
        async with authorized_servers((self.service,), self.access) as servers:
            self.assertEqual(servers, ())

    async def test_simultaneous_clients_see_only_their_tools(self):
        platform = {"pool": {"pool_snapshot", "other"}}
        service = replace(self.service, tools=("pool_snapshot", "other"))
        auth = Authorization(lambda *_: ToolPolicy(platform, platform, {"pool": {"other"}}))
        bob = auth.authorize(CallContext("user", "bob", "room"), "example")
        async with (
            authorized_servers((service,), self.access) as first,
            authorized_servers((service,), bob) as second,
            Client(first[0].url, mode="legacy") as alice_client,
            Client(second[0].url, mode="legacy") as bob_client,
        ):
            left, right = await asyncio.gather(alice_client.list_tools(), bob_client.list_tools())
            self.assertEqual([tool.name for tool in left.tools], ["pool_snapshot"])
            self.assertEqual(right.tools, [])
            with self.assertRaises(MCPError):
                await bob_client.call_tool("pool_snapshot", {})
            await alice_client.call_tool("pool_snapshot", {})
            self.assertEqual(self.log.read_text().splitlines(), ["pool_snapshot"])

    async def test_transport_shutdown_preserves_caller_failure(self):
        with self.assertRaisesRegex(PermissionError, "revoked"):
            async with authorized_servers((self.service,), self.access):
                raise PermissionError("revoked")

    async def test_changing_upstream_arguments_separates_persistent_directories(self):
        agent = CodexRuntime(
            persist=True,
            isolation=Isolation(self.access, "session"),
            provider=ModelProvider("demo", "test", "https://example.invalid"),
        )
        with (
            patch("pathlib.Path.home", return_value=self.log.parent),
            patch("agent_foundry.codex.AsyncCodex", side_effect=OSError("offline")) as launch,
        ):
            directories = []
            other = replace(self.service, args=("demo_mcp.py",))
            for server in (self.service, self.service, other):
                with self.assertRaises(AgentError):
                    await replace(agent, servers=(server,)).execute(Request("test"))
                directories.append(launch.call_args.args[0].cwd)
        self.assertEqual(directories[0], directories[1])
        self.assertNotEqual(directories[0], directories[2])
