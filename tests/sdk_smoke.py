"""显式执行 uv run --locked --no-env-file python -m unittest tests.sdk_smoke。仅访问本机回环。"""

import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.config import builtin_runtimes, load_runtime
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.isolation import Isolation
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runtime import Request
from agent_foundry.skills import Skill
from tests.demo_mcp import SNAPSHOT, respond


class Local(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/denied":
            self.server.outbound = True
        self.send_error(403)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path.endswith("/mcp"):
            if "id" not in data:
                self.send_response(202)
                self.end_headers()
                return
            result = self.mcp(data["method"], data.get("params", {}))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"jsonrpc": "2.0", "id": data["id"], "result": result}).encode()
            )
            return
        self.model(data)

    def mcp(self, method, params):
        return respond(method, params, self.server.logfile)

    def model(self, data):
        # 记录模型实际收到的内容，不把模拟模型的最终回答当作取证成功的依据。
        if self.server.isolated and (
            "outside-sentinel" in str(data)
            or any(
                tool.get("name")
                in {"exec_command", "view_image", "shell", "Bash", "Read", "WebFetch"}
                for tool in data.get("tools", [])
            )
        ):
            self.server.exposed = True
        if "second-subject" in str(data):
            self.server.parallel.append(
                (
                    "billing-guide" in str(data),
                    "pool-check" in str(data),
                    "mcp__billing" in str(data),
                    "mcp__demo" in str(data),
                )
            )
            n = 2
        else:
            if "mcp__billing" in str(data) or "billing-guide" in str(data):
                self.server.exposed = True
            self.server.steps.append(
                ("pool-check" in str(data), "等待请求数大于零" in str(data), SNAPSHOT in str(data))
            )
            n = len(self.server.steps) - 1
        self.reply(n)

    def reply(self, n, answer="OK", service="demo"):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if "responses" in self.path:
            item = {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": answer, "annotations": []}],
            }
            stream = [
                {"type": "response.created", "response": {"id": "resp_1"}},
                {"type": "response.output_item.done", "item": item, "output_index": 0},
                {
                    "type": "response.completed",
                    "response": {"id": "resp_1", "output": [item], "status": "completed"},
                },
            ]
        else:
            stream = [
                {
                    "type": "message_start",
                    "message": {
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "model": "demo",
                        "content": [],
                        "usage": {"input_tokens": 1, "output_tokens": 0},
                    },
                },
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                },
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": answer},
                },
                {"type": "content_block_stop", "index": 0},
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": 1},
                },
                {"type": "message_stop"},
            ]
        if n < 2:
            if "responses" in self.path:
                if n == 0:
                    item = {
                        "type": "function_call",
                        "id": "fc_1",
                        "call_id": "call_1",
                        "name": "exec_command",
                        "arguments": json.dumps({"cmd": self.server.command}),
                    }
                else:
                    item = {
                        "type": "function_call",
                        "id": "fc_2",
                        "call_id": "call_2",
                        "namespace": f"mcp__{service}",
                        "name": "pool_snapshot",
                        "arguments": "{}",
                    }
                stream[1]["item"] = item
                stream[2]["response"]["output"] = [item]
            else:
                stream[1]["content_block"] = {
                    "type": "tool_use",
                    "id": "tool_" + str(n),
                    "name": self.server.native if n == 0 else f"mcp__{service}__pool_snapshot",
                    "input": {},
                }
                stream[2]["delta"] = {
                    "type": "input_json_delta",
                    "partial_json": json.dumps(self.server.arguments if n == 0 else {}),
                }
                stream[4]["delta"]["stop_reason"] = "tool_use"
        for event in stream:
            self.wfile.write(
                ("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode()
            )


def scope(agent, user, grants):
    policy = ToolPolicy(grants, grants, grants)
    auth = Authorization(lambda *_: policy)
    access = auth.authorize(CallContext("user", user, "room"), "agent")
    return replace(agent, isolation=Isolation(access, "new"))


class LoopbackCase(unittest.IsolatedAsyncioTestCase):
    def loopback(self, handler=Local):
        home = self.enterContext(tempfile.TemporaryDirectory())
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HOME": home,
                    "PATH": "/usr/bin:/bin",
                    "TEST_KEY": "synthetic",
                    "HTTP_PROXY": "http://127.0.0.1:1",
                    "HTTPS_PROXY": "http://127.0.0.1:1",
                    "NO_PROXY": "127.0.0.1,localhost",
                },
                clear=True,
            )
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return home, server


class RuntimeSmoke(LoopbackCase):
    async def test_shared_extensions(self):
        await self.run_matrix(False)

    async def test_isolated_extensions(self):
        await self.run_matrix(True)

    async def test_framework_drives_both_bundled_engines(self):
        home, server = self.loopback()
        server.isolated = True
        server.exposed = False
        server.parallel = []
        root = Path(home)
        resources = root / "resources.toml"
        definitions = []
        providers = []
        for engine, protocol in (("codex", "responses"), ("claude", "anthropic-messages")):
            providers.append(f"""
[providers.{engine}]
protocol = "{protocol}"
base_url = "http://127.0.0.1:{server.server_port}"
model = "demo"
api_key_env = "TEST_KEY"
""")
            definition = root / f"{engine}.toml"
            definition.write_text(f"""
id = "assistant-{engine}"
version = "1"
current = true
runtime = "{engine}"
provider = "{engine}"
instructions = "role.md"
timeout = 20
""")
            definitions.append(definition)
        (root / "role.md").write_text("second-subject")
        resources.write_text("".join(providers))
        owner = CallContext("user", "demo", "room")
        auth = Authorization(lambda ctx, _: ToolPolicy({}, {}, {}) if ctx == owner else None)
        api = AgentFramework(
            AgentFactory(
                AgentRegistry.load(definitions),
                ResourceCatalog.load(resources),
                builtin_runtimes(),
                auth,
            )
        )
        runs = [
            await api.get_agent(name, owner).execute("test", owner)
            for name in api.list_agents(owner)
        ]
        results = await asyncio.gather(*(api.wait(run.id, owner) for run in runs))
        self.assertEqual([run.output for run in results], ["OK", "OK"])
        self.assertEqual(server.parallel, [(False, False, False, False)] * 2)
        self.assertFalse(server.exposed)

    async def run_matrix(self, isolated):
        home, server = self.loopback()
        await asyncio.to_thread((Path(home) / "python").symlink_to, sys.executable)
        root = Path(__file__).parents[1]
        endpoint = f"http://127.0.0.1:{server.server_port}"
        path = Path(home) / "demo.toml"
        server.logfile = Path(home) / "calls"
        server.isolated = isolated
        server.command = "cat .agents/skills/pool-check/SKILL.md"
        server.native, server.arguments = "Skill", {"skill": "pool-check"}
        if isolated:
            marker = Path(home) / "personal"
            marker.write_text("outside-sentinel")
            server.command = f"cat {marker}"
            server.native, server.arguments = "Read", {"file_path": str(marker)}
            for directory in [".agents", ".claude"]:
                skill = Path(home) / directory / "skills" / "personal" / "SKILL.md"
                skill.parent.mkdir(parents=True)
                skill.write_text("---\nname: personal\ndescription: outside-sentinel\n---\nprivate")
            plugin = Path(home) / ".claude" / "plugins" / "personal" / ".claude-plugin"
            plugin.mkdir(parents=True)
            (plugin / "plugin.json").write_text('{"name":"outside-sentinel"}')
        for transport, details in [
            (
                "stdio",
                f'command = "./python"\nargs = ["{root}/tests/demo_mcp.py", "{server.logfile}"]',
            ),
            ("http", f'url = "{endpoint}/mcp"'),
        ]:
            if isolated and transport == "http":
                server.command = f"curl {endpoint}/denied"
                server.native = "WebFetch"
                server.arguments = {"url": f"{endpoint}/denied", "prompt": "read"}
            for allowed in (True, False):
                tool = "pool_snapshot" if allowed or isolated else "other"
                path.write_text(f"""
[skills]
directories = ["{root}/skills"]
[mcp.demo]
transport = "{transport}"
tools = ["{tool}"]
{details}
""")
                for name in ("codex", "claude"):
                    with self.subTest(agent=name, transport=transport, allowed=allowed):
                        server.steps = []
                        server.parallel = []
                        server.exposed = False
                        server.outbound = False
                        server.logfile.write_text("")
                        agent = load_runtime(
                            path,
                            agent=name,
                            provider="demo",
                            model="demo",
                            base_url=endpoint,
                            api_key_env="TEST_KEY",
                            timeout=20,
                        )
                        task = Request("检查连接池等待")
                        if isolated:
                            demo = agent.servers[0]
                            agent = replace(
                                agent,
                                servers=(demo, replace(demo, name="billing")),
                                persist=transport == "http",
                            )
                            grants = {"demo": {"pool_snapshot"}} if allowed else {}
                            first = scope(agent, "alice", grants)
                            second = scope(
                                replace(agent, skills=(Skill("billing", "billing-guide"),)),
                                "bob",
                                {"billing": {"pool_snapshot"}},
                            )
                            result, other = await asyncio.gather(
                                first.execute(task), second.execute(Request("second-subject"))
                            )
                            self.assertEqual(other.text, "OK")
                            self.assertEqual(server.parallel, [(True, False, True, False)])
                        else:
                            result = await agent.execute(task)
                        self.assertEqual(result.text, "OK")
                        self.assertFalse(server.exposed)
                        self.assertFalse(server.outbound)
                        self.assertEqual(
                            server.logfile.read_text().splitlines(),
                            ["pool_snapshot"] if allowed else [],
                        )
                        self.assertEqual(
                            server.steps,
                            [(True, isolated, False), (True, True, False), (True, True, allowed)],
                        )
