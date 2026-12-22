"""lark-oapi 1.10.0 的 ws.Client 共用模块事件循环和日志器，每个客户端独占子进程。"""

import asyncio
import multiprocessing
import os
from collections.abc import Callable
from importlib import import_module
from multiprocessing.connection import Connection, wait
from threading import Thread
from urllib.parse import parse_qs, urlsplit

type Worker = Callable[[str, str, Connection, bool], None]


class RejectedFrame(ValueError):
    """上层已审计的不合规事件，保留连接。"""


class _Events:
    """只交给 SDK 的已认证 WebSocket。保留原始事件结构供两种接入方式共同校验。"""

    def __init__(self, pipe: Connection) -> None:
        self.pipe = pipe

    def _do_without_validation(self, payload: bytes) -> None:
        self.pipe.send_bytes(payload)


async def _run(app_id: str, secret: str, pipe: Connection, probe: bool) -> None:
    # SDK 无公开的异步启停接口。只在子进程内导入，让 SDK 绑定当前循环。
    sdk = import_module("lark_oapi.ws.client")
    client = sdk.Client(
        app_id,
        secret,
        log_level=sdk.LogLevel.CRITICAL,
        event_handler=None if probe else _Events(pipe),
        auto_reconnect=False,
    )
    try:
        if probe:
            # 端点 URL 含临时凭据，只在子进程检查 SDK 握手依赖的字段。
            endpoint = urlsplit(client._get_conn_url())
            params = parse_qs(endpoint.query)
            if (
                endpoint.scheme != "wss"
                or not endpoint.hostname
                or sdk.DEVICE_ID not in params
                or sdk.SERVICE_ID not in params
            ):
                raise ConnectionError("feishu_connection_failed")
            pipe.send_bytes(b"discovered")
            return
        await client._connect()
    except (sdk.ClientException, sdk.ServerException) as exc:
        if isinstance(exc, sdk.ClientException) or exc.code in (401, 403, sdk.AUTH_FAILED):
            pipe.send_bytes(b"authentication")
            return
        raise
    pipe.send_bytes(b"connected")
    loop = asyncio.get_running_loop()
    stopped = asyncio.Event()
    # SDK 在自己的接收任务中重新抛出断线异常。只让宿主观察到断线状态。
    loop.set_exception_handler(lambda _loop, _context: stopped.set())
    loop.add_reader(pipe.fileno(), stopped.set)
    try:
        tasks = [
            asyncio.create_task(client._ping_loop()),
            asyncio.create_task(client._conn.wait_closed()),
            asyncio.create_task(stopped.wait()),
        ]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        loop.remove_reader(pipe.fileno())
        await client._disconnect()


def run_sdk(app_id: str, secret: str, pipe: Connection, probe: bool) -> None:
    with pipe:
        try:
            asyncio.run(_run(app_id, secret, pipe, probe))
        except Exception:
            # 关闭专用管道即通知宿主连接失败，不透传 SDK 异常。
            raise SystemExit(1) from None


class _SdkProcess:
    def __init__(self, app_id: str, secret: str, *, worker: Worker, probe: bool) -> None:
        context = multiprocessing.get_context("spawn")
        self.pipe, child = context.Pipe()
        self.process = context.Process(
            target=worker, args=(app_id, secret, child, probe), daemon=True
        )
        self.process.start()
        child.close()
        try:
            status = self.pipe.recv_bytes() if self.pipe.poll(20) else None
        except (OSError, EOFError):
            status = None
        if status != (b"discovered" if probe else b"connected"):
            self.release()
            if status == b"authentication":
                raise PermissionError("feishu_authentication_failed")
            raise ConnectionError("feishu_connection_failed")

    def release(self) -> None:
        self.process.join(2)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join()
        self.pipe.close()
        self.process.close()


def probe_endpoint(app_id: str, secret: str, *, worker: Worker = run_sdk) -> None:
    _SdkProcess(app_id, secret, worker=worker, probe=True).release()


class SdkSocket(_SdkProcess):
    def __init__(self, app_id: str, secret: str, *, worker: Worker = run_sdk) -> None:
        super().__init__(app_id, secret, worker=worker, probe=False)

    def listen(self, receive: Callable[[bytes], None], disconnected: Callable[[], None]) -> None:
        # 读线程可能还在等待模型。单独监测 SDK 退出，不让断线前的请求继续交付。
        sentinel = os.dup(self.process.sentinel)

        def monitor() -> None:
            try:
                wait([sentinel])
            finally:
                os.close(sentinel)
            disconnected()

        def read() -> None:
            try:
                while True:
                    body = self.pipe.recv_bytes()
                    try:
                        receive(body)
                    except RejectedFrame:
                        continue
            except Exception:
                # 管道关闭或接收方异常都须终止本实例，禁止把业务异常交给线程日志器。
                disconnected()

        Thread(target=read, daemon=True).start()
        Thread(target=monitor, daemon=True).start()

    def stop(self) -> None:
        try:
            self.pipe.send_bytes(b"stop")
        except OSError:
            # 断线时对端已关闭管道，仍须回收子进程。
            return self.release()
        self.release()
