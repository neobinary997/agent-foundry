"""显式执行 uv run --locked --no-env-file python -m unittest tests.sdk_smoke。仅访问本机回环。"""

import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from agent_foundry.config import load_runtime
from agent_foundry.runtime import Request
from tests.demo_mcp import SNAPSHOT, respond


class Local(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path == "/mcp":
            if "id" not in data:
                self.send_response(202)
                self.end_headers()
                return
            result = respond(data["method"], data.get("params", {}))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"jsonrpc": "2.0", "id": data["id"], "result": result}).encode()
            )
            return
        # 记录模型实际收到的内容，不把模拟模型的最终回答当作取证成功的依据。
        self.server.steps.append(
            ("pool-check" in str(data), "等待请求数大于零" in str(data), SNAPSHOT in str(data))
        )
        n = len(self.server.steps) - 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if "responses" in self.path:
            item = {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "OK", "annotations": []}],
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
                    "delta": {"type": "text_delta", "text": "OK"},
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
                        "arguments": json.dumps({"cmd": "cat .agents/skills/pool-check/SKILL.md"}),
                    }
                else:
                    item = {
                        "type": "function_call",
                        "id": "fc_2",
                        "call_id": "call_2",
                        "namespace": "mcp__demo",
                        "name": "pool_snapshot",
                        "arguments": "{}",
                    }
                stream[1]["item"] = item
                stream[2]["response"]["output"] = [item]
            else:
                stream[1]["content_block"] = {
                    "type": "tool_use",
                    "id": "tool_" + str(n),
                    "name": "Skill" if n == 0 else "mcp__demo__pool_snapshot",
                    "input": {},
                }
                stream[2]["delta"] = {
                    "type": "input_json_delta",
                    "partial_json": json.dumps({"skill": "pool-check"} if n == 0 else {}),
                }
                stream[4]["delta"]["stop_reason"] = "tool_use"
        for event in stream:
            self.wfile.write(
                ("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode()
            )


class RuntimeSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_shared_extensions(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Local))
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
        await asyncio.to_thread((Path(home) / "python").symlink_to, sys.executable)
        root = Path(__file__).parents[1]
        endpoint = f"http://127.0.0.1:{server.server_port}"
        path = Path(home) / "demo.toml"
        for transport, details in [
            (
                "stdio",
                f'command = "./python"\nargs = ["{root}/tests/demo_mcp.py"]',
            ),
            ("http", f'url = "{endpoint}/mcp"'),
        ]:
            for allowed in (True, False):
                tool = "pool_snapshot" if allowed else "other"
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
                        agent = load_runtime(
                            path,
                            agent=name,
                            provider="demo",
                            model="demo",
                            base_url=endpoint,
                            api_key_env="TEST_KEY",
                            timeout=20,
                        )
                        result = await agent.execute(Request("检查连接池等待"))
                        self.assertEqual(result.text, "OK")
                        self.assertEqual(
                            server.steps,
                            [(True, False, False), (True, True, False), (True, True, allowed)],
                        )
