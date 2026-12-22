"""在回环地址上用临时 SQLite 和隔离收发验证 Web 后台。"""

import argparse
import secrets
import sys
from collections.abc import Callable, Mapping
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

import uvicorn

from agent_foundry.bootstrap import Application, StorageBackend, start
from agent_foundry.channels import ExternalIdentity, MockIdentitySource
from agent_foundry.channels.adapters import AuthenticatedMessage, ChannelRegistry, ChannelUpdate
from agent_foundry.channels.connections import ChannelOptions
from agent_foundry.channels.feishu.adapter import FEISHU
from agent_foundry.channels.http import create_app
from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS
from agent_foundry.framework.interfaces.runtime import (
    ModelCallResult,
    ModelUsage,
    Request,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.test_channel_adapters import Loopback, LoopbackConnection


def register_offline_runtime(app: Application[object]) -> None:
    # 仅在实际进入引擎后选择本轮样本，避免被拒的请求把故障或用量留给其他实例。
    def select_sample(request: Request) -> None:
        if request.message == "追问":
            usage = ModelUsage(
                UsageSource.RUNTIME, UsageGranularity.CALL, input_tokens=12, output_tokens=4
            )
            call = ModelCallResult(UsageGranularity.CALL, model="offline", usage=usage)
            runtime.enqueue(SimulationPlan(model_calls=(call,)))
        elif request.message == "独立失败":
            runtime.enqueue(SimulationPlan(failure="offline_failure"))

    runtime = SimulatedRuntime(observe_request=select_sample)
    app.runtimes.register("offline", runtime)


class OfflineFeishu(Loopback):
    def options(self) -> ChannelOptions:
        registry = ChannelRegistry()
        registry.register(FEISHU, self)
        return ChannelOptions(adapters=registry)

    def test_connection(self, method: str, fields: Mapping[str, str]) -> None:
        if fields["app_secret"] == "invalid":
            raise PermissionError("offline_authentication_failed")

    def start(
        self,
        method: str,
        fields: Mapping[str, str],
        receive: Callable[[AuthenticatedMessage], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> LoopbackConnection:
        self.test_connection(method, fields)
        return super().start(method, fields, receive, notify)

    def exercise(self, app_id: str, app: Application[object]) -> int:
        connection = self.connections.get(app_id)
        if not connection or not connection.receiver:
            return 0
        receive = connection.receiver
        runtime = app.runtimes.resolve("offline")
        assert isinstance(runtime, SimulatedRuntime)
        before = len(connection.outbox)
        for text in ("/new 首问", "追问", "/new 独立失败"):
            calls = runtime.call_count
            receive(
                AuthenticatedMessage(app_id, "ou-tester", "chat", uuid4().hex, uuid4().hex, text)
            )
            if runtime.call_count == calls:
                break
        return len(connection.outbox) - before


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    static = Path("frontend/dist")
    if not (static / "index.html").is_file():
        parser.error("请先在 frontend/ 执行 bun run build")
    source = MockIdentitySource(
        bindings=[
            (ExternalIdentity("web", "console", account.value), account)
            for account in DEVELOPMENT_ACCOUNTS
        ]
    )
    feishu = OfflineFeishu()
    with (
        TemporaryDirectory() as directory,
        closing(
            start(
                StorageBackend.SQLITE,
                sqlite_path=Path(directory) / "console.sqlite",
                identity_source=source,
                channel_key=secrets.token_bytes(32),
                channel_options=feishu.options(),
                retain_messages=True,
                retain_native_history=True,
            )
        ) as app,
    ):
        register_offline_runtime(app)
        web = create_app(app, static, application_id="console", dev_login=True)

        def receive() -> None:
            print(
                "仅限合成数据。后台配置后在此输入 App ID，模拟两轮对话和一次独立失败。", flush=True
            )
            for line in sys.stdin:
                print(f"本地回复数 {feishu.exercise(line.strip(), app)}", flush=True)

        Thread(target=receive, daemon=True).start()
        uvicorn.run(web, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
