import http.cookiejar
import json
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn
from jsonschema import Draft202012Validator

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import ExternalIdentity, IdentitySource
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.channels.http import create_app
from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS, MockIdentitySource

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[1] / "agent_foundry/channels/http/openapi.json").read_text()
)


class WebHttpCase(unittest.TestCase):
    """启动临时 SQLite 和回环 HTTP，按 OpenAPI 校验请求与响应。"""

    application_id = "test-console"
    channel_key: bytes | None = None
    channel_options: ChannelOptions | None = None
    provider_credentials: dict[str, str] | None = None
    retain_messages = False
    retain_native_history = False
    dev_login = True
    password_file: Path | None = None

    def identity_source(self) -> IdentitySource[object]:
        return MockIdentitySource(
            bindings=[
                (ExternalIdentity("web", self.application_id, account.value), account)
                for account in DEVELOPMENT_ACCOUNTS
            ]
        )

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.start_web()

    def start_web(self) -> None:
        self.app = start(
            StorageBackend.SQLITE,
            sqlite_path=Path(self.directory.name) / "test.sqlite",
            identity_source=self.identity_source(),
            channel_key=self.channel_key,
            retain_messages=self.retain_messages,
            retain_native_history=self.retain_native_history,
            provider_credentials=self.provider_credentials,
            channel_options=self.channel_options,
        )
        api = create_app(
            self.app,
            Path(self.directory.name),
            application_id=self.application_id,
            dev_login=self.dev_login,
            password_file=self.password_file,
        )
        self.server = uvicorn.Server(
            uvicorn.Config(api, access_log=False, log_config=None, proxy_headers=False)
        )
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        self.thread = threading.Thread(target=self.server.run, args=([listener],))
        self.thread.start()
        self.cookies = http.cookiejar.CookieJar()
        self.client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def tearDown(self) -> None:
        self.stop_web()
        self.directory.cleanup()

    def stop_web(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive(), "Uvicorn 未正常关闭")
        self.app.close()

    def request(self, path: str, body: object | None = None) -> tuple[int, dict[str, object]]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            response = self.client.open(req, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.headers.get_content_type(), "application/json")
            payload = json.load(response)
            operation = CONTRACT["paths"][path][req.get_method().lower()]
            result = operation["responses"][str(response.status)]
            schemas = CONTRACT["components"]
            schema = result["content"]["application/json"]["schema"]
            Draft202012Validator({"components": schemas, **schema}).validate(payload)
            if body is not None:
                schema = operation["requestBody"]["content"]["application/json"]["schema"]
                validator = Draft202012Validator({"components": schemas, **schema})
                self.assertEqual(validator.is_valid(body), response.status != 400)
            return response.status, payload
