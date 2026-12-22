import json
import os
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

from agent_foundry.framework.interfaces.resources import ProviderConfig
from agent_foundry.framework.interfaces.runtime import Request, Runtime
from agent_foundry.runtimes.sdk import SDKRuntime
from tests.contracts import claude_server, codex_server, runtime_contract


class Loopback:
    def __init__(self, case: TestCase, engine: str, failing: bool = False) -> None:
        self.requests: list[tuple[str, str, str]] = []
        self.commentary = False
        self.usage_mode = "normal"
        fixture = self
        requests = self.requests

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def do_POST(self) -> None:
                if self.headers.get("Authorization") != "Bearer synthetic":
                    self.send_error(401)
                    return
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(
                    (self.path, payload["model"], json.dumps(payload, ensure_ascii=False))
                )
                if engine == "codex":
                    codex_server.respond(self, failing, commentary=fixture.commentary)
                else:
                    claude_server.respond(self, failing, usage_mode=fixture.usage_mode)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        case.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        case.addCleanup(thread.join)
        case.addCleanup(server.shutdown)
        name = f"FOUNDRY_TEST_{server.server_port}"
        os.environ[name] = "synthetic"
        case.addCleanup(os.environ.pop, name)
        protocol = "responses" if engine == "codex" else "anthropic_messages"
        self.config = ProviderConfig(
            protocol,
            "deepseek-flash",
            f"http://127.0.0.1:{server.server_port}/service",
            f"env:{name}",
        )


class CodexContract(runtime_contract.RuntimeContract):
    engine = "codex"

    def create_runtime(self, *, failing: bool = False) -> Runtime:
        self.config = Loopback(self, self.engine, failing).config
        runtime = SDKRuntime(self.engine, {self.config.endpoint: self.config.credential_ref})
        self.addCleanup(runtime.close)
        return runtime

    def request(self, *, retain_native_history: bool = False) -> Request:
        return replace(
            runtime_contract.report_request(retain_native_history=retain_native_history),
            provider=self.config,
            workdir=Path(self.enterContext(TemporaryDirectory())),
        )


class ClaudeContract(CodexContract):
    engine = "claude"
