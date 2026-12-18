"""Run the isolated alert chain beside opspilot-lab. No external delivery by default."""

import argparse
import asyncio
import getpass
import os
import re
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import timedelta
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.responses import Response
from opspilot import queue
from opspilot.alerts import Lifecycle
from opspilot.alerts.pipeline import RULES, Pipeline, create_app
from opspilot.alerts.storage import Coordinator
from opspilot.notifications.dispatch import Card, Delivery, Transport
from opspilot.sessions import Identity, metadata
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema
from starlette.types import Receive, Scope, Send

from .feishu import TestBot, authorize, viewer

BASE = "http://127.0.0.1:18713"


class LocalCards:
    def send(self, key: str, message_id: str | None, card: Card) -> str:
        current = message_id or f"offline-{key}"
        print("离线卡片", current, card.title, card.url or "", flush=True)
        return current


class Server(uvicorn.Server):
    # Both listeners share asyncio.run's Ctrl+C handler and stop together.
    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


@contextmanager
def observer(token: str) -> Iterator[None]:
    compose = Path(__file__).resolve().parents[2] / "lab" / "compose.alerting.yaml"
    project = "opspilot-alerting-" + secrets.token_hex(5)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "alert-token"
        path.write_text(token)
        # Compose mounts just this file into the unprivileged Alertmanager container.
        path.chmod(0o444)

        def run(*args: str) -> None:
            subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    os.devnull,
                    "-f",
                    str(compose),
                    "-p",
                    project,
                    *args,
                ],
                env={**os.environ, "ALERT_WEBHOOK_TOKEN_FILE": str(path)},
                check=True,
            )

        try:
            run("up", "-d", "--pull", "never", "--no-build")
            yield
        finally:
            run("down")


async def serve(app: FastAPI, key: str, password: str) -> None:
    async def ingress(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and scope["path"] == "/webhooks/alertmanager"
        ):
            await app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close"})
        else:
            await Response(status_code=404)(scope, receive, send)

    servers = [
        Server(uvicorn.Config(ingress, host="0.0.0.0", port=18090, access_log=False)),
        Server(
            uvicorn.Config(
                viewer(app, key, password, BASE), host="127.0.0.1", port=18713, access_log=False
            )
        ),
    ]
    tasks = [asyncio.create_task(server.serve()) for server in servers]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for server in servers:
            server.should_exit = True
        await asyncio.gather(*tasks)


async def exercise(app: FastAPI, pipeline: Pipeline, key: str, scenario: str) -> None:
    # Only the external test driver can inject lab faults. No injection tools in Runtime.
    from lab.loadtest.replay import window

    async with httpx.AsyncClient(base_url="http://127.0.0.1:29090", trust_env=False) as prom:
        async with asyncio.timeout(60):
            while True:
                await asyncio.sleep(1)
                try:
                    targets = await prom.get("/api/v1/targets")
                    receivers = await prom.get("/api/v1/alertmanagers")
                except httpx.ConnectError:
                    continue
                if (
                    targets.is_success
                    and receivers.is_success
                    and any(
                        t["health"] == "up" and t["labels"]["job"] == "orders"
                        for t in targets.json()["data"]["activeTargets"]
                    )
                    and receivers.json()["data"]["activeAlertmanagers"]
                ):
                    break

    def latest() -> str | None:
        with Session(pipeline.engine) as db:
            return db.scalar(select(Coordinator.key).order_by(Coordinator.sequence.desc()).limit(1))

    expected = {"hold": "连接获取受阻", "sql": "绝对慢查询", "downstream": "下游调用超时"}
    for mode in tuple(expected) if scenario == "all" else (scenario,):
        known = await asyncio.to_thread(latest)
        print("开发故障演练", mode, flush=True)
        for phase in ("normal", mode, "recovery"):
            await asyncio.to_thread(window, phase, False, 12)
        async with asyncio.timeout(45):
            while True:
                job = await asyncio.to_thread(latest)
                if job and job != known:
                    with Session(pipeline.engine) as db:
                        delivery = db.get(Delivery, job)
                        if (
                            delivery
                            and delivery.message_id
                            and delivery.phase == "finished"
                            and delivery.recovered
                            and not delivery.pending
                        ):
                            break
                await asyncio.sleep(1)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as api:
            path = f"/reports/{job}"
            if (await api.get(path)).status_code != 401:
                raise RuntimeError("匿名访问未被拒绝")
            page = await api.get(path, headers={"Authorization": f"Bearer {key}"})
            if expected[mode] not in page.raise_for_status().text:
                raise RuntimeError(f"{mode} 未定位预期阻塞点，请检查报告")
        print(mode, expected[mode], "已核对授权页和恢复通知", flush=True)


async def run_demo(
    app: FastAPI,
    pipeline: Pipeline,
    key: str,
    password: str,
    scenario: str | None,
    interactive: bool,
) -> None:
    if not scenario:
        await serve(app, key, password)
        return
    server = asyncio.create_task(serve(app, key, password))
    demo = asyncio.create_task(exercise(app, pipeline, key, scenario))
    try:
        done, _ = await asyncio.wait((server, demo), return_when=asyncio.FIRST_COMPLETED)
        if server in done:
            await server
            raise RuntimeError("演练服务提前结束")
        await demo
        if interactive:
            print("报告页已就绪。请在本机点击卡片，用户名 demo，验证后按 Ctrl+C。", flush=True)
            await server
    finally:
        demo.cancel()
        server.cancel()
        await asyncio.gather(server, demo, return_exceptions=True)


def run(
    port: int, transport: Transport, password: str, scenario: str | None, interactive: bool
) -> None:
    os.environ["OPSPILOT_LAB_PROMETHEUS_PORT"] = "29090"
    schema = "alerting_" + secrets.token_hex(8)
    engine = create_engine(
        f"postgresql+psycopg://postgres@127.0.0.1:{port}/queue11_dev",
        execution_options={"schema_translate_map": {None: schema}},
    )
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
            metadata.create_all(connection)
            queue.metadata.create_all(connection)
        token = secrets.token_urlsafe(32)
        key = secrets.token_hex()
        pipeline = Pipeline(
            engine,
            transport,
            base_url=BASE,
            subject="developer",
            lifecycle=Lifecycle(RULES, cooldown=timedelta(seconds=10))
            if scenario == "all"
            else None,
        )
        app = create_app(
            pipeline, token, {key: Identity("developer", "local", frozenset({"orders"}))}
        )
        print(f"开发演练 schema={schema}，按 Ctrl+C 结束。", flush=True)
        with observer(token):
            asyncio.run(run_demo(app, pipeline, key, password, scenario, interactive))
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres-port", type=int)
    parser.add_argument(
        "--exercise",
        choices=["hold", "sql", "downstream", "all"],
        help="在本机 orders 实验环境自动注入短时故障并验证恢复；all 将冷却期临时设为 10 秒",
    )
    parser.add_argument("--viewer", action="store_true", help="设置本机报告页登录口令")
    parser.add_argument("--feishu", action="store_true", help="手动授权测试群消息")
    args = parser.parse_args()
    if args.postgres_port is None:
        mapped = subprocess.check_output(
            ["docker", "port", "opspilot-queue-11-dev", "5432"], text=True
        ).strip()
        if not mapped.startswith("127.0.0.1:"):
            parser.error("请先启动本机 opspilot-queue-11-dev 开发容器")
        args.postgres_port = int(mapped.split(":")[1])
    if not 1 <= args.postgres_port <= 65535:
        parser.error("invalid PostgreSQL port")
    password = secrets.token_hex()
    if args.feishu or args.viewer:
        if not sys.stdin.isatty():
            parser.error("需本机交互终端")
        password = getpass.getpass("设置报告页 demo 用户临时口令（至少 8 位英文字母或数字）：")
        if not re.fullmatch(r"[a-zA-Z0-9]{8,}", password):
            parser.error("临时口令格式错误")
    if not args.feishu:
        run(args.postgres_port, LocalCards(), password, args.exercise, args.viewer)
        return
    chat = input("测试群 ID：").strip()
    if not re.fullmatch(r"oc_[a-zA-Z0-9_-]+", chat):
        parser.error("测试群 ID 格式错误")
    if input(f"演练期间向 {chat} 发送并更新多张开发告警卡片？输入 YES 确认：") != "YES":
        return
    with httpx.Client(base_url="https://open.feishu.cn", trust_env=False, timeout=10) as client:
        authorize(
            client, getpass.getpass("App ID：").strip(), getpass.getpass("App Secret：").strip()
        )
        run(args.postgres_port, TestBot(client, chat), password, args.exercise, True)


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        main()
