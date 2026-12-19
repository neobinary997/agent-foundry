"""Interactive Feishu card smoke test. Run manually in a private local terminal."""

import asyncio
import getpass
import json
import re
import secrets
import sys
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from opspilot.api.application import diagnostic_app
from opspilot.evidence.models import Window
from opspilot.notifications.dispatch import Card, Feishu, Notice, Notifications
from opspilot.sessions import Identity, metadata
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

BASE = "http://127.0.0.1:18712"


def authorize(client: httpx.Client, app_id: str, secret: str) -> None:
    if str(client.base_url).rstrip("/") != "https://open.feishu.cn":
        raise ValueError("Only the Feishu app endpoint is supported")
    response = client.post(
        "/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": secret},
    )
    response.raise_for_status()
    data = response.json()
    token = data.get("tenant_access_token")
    if data.get("code") != 0 or not isinstance(token, str) or not token:
        raise RuntimeError(f"飞书鉴权未通过，请检查自建应用配置（错误码 {data.get('code')}）")
    client.headers["Authorization"] = f"Bearer {token}"


class TestBot(Feishu):
    def send(self, key: str, message_id: str | None, card: Card) -> str:
        return super().send(
            key, message_id, card.model_copy(update={"title": "【开发演练】" + card.title})
        )


def viewer(app: FastAPI, key: str, password: str, base: str = BASE) -> FastAPI:
    # Only the report page is exposed to the local browser. The API remains in-process.
    local = FastAPI(openapi_url=None)
    login = HTTPBasic()

    @local.get("/reports/{diagnosis_id}")
    async def show(
        diagnosis_id: str, request: Request, auth: Annotated[HTTPBasicCredentials, Depends(login)]
    ):
        if request.headers.get("host") != urlsplit(base).netloc:
            raise HTTPException(403)
        if auth.username != "demo" or not secrets.compare_digest(auth.password, password):
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base) as api:
            page = await api.get(
                f"/reports/{diagnosis_id}", headers={"Authorization": f"Bearer {key}"}
            )
        return HTMLResponse(page.content, status_code=page.status_code, headers=dict(page.headers))

    return local


async def run(bot: Feishu, password: str) -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    metadata.create_all(engine)
    key = secrets.token_hex()
    app = diagnostic_app(engine, {key: Identity("developer", "local", frozenset({"orders"}))})
    notify = Notifications(engine, bot, BASE)
    dataset = Path("evals/datasets/dev/orders.jsonl")
    rows = (await asyncio.to_thread(dataset.read_text)).splitlines()
    pair = {"baseline": json.loads(rows[0]), "incident": json.loads(rows[1])}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as api:
        record = (
            (
                await api.post(
                    "/diagnoses",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "request_id": "demo",
                        "event_id": "demo",
                        "service": "orders",
                        "pair": pair,
                    },
                )
            )
            .raise_for_status()
            .json()
        )
    notice = Notice(
        diagnosis_id=record["diagnosis_id"],
        phase="started",
        severity="critical",
        window=Window.model_validate(pair["incident"]),
    )
    for phase in ("started", "finished"):
        if notify.publish(notice.model_copy(update={"phase": phase})).status != "delivered":
            raise RuntimeError("飞书未确认投递，请检查权限、群 ID 和机器人发言权限。")
        if phase == "started":
            await asyncio.sleep(2)
    print(
        "已发送并更新同一张演练卡片。在本机打开链接，用户名 demo，使用刚设置的临时口令。按 Ctrl+C 结束。"
    )
    config = uvicorn.Config(
        viewer(app, key, password), host="127.0.0.1", port=18712, access_log=False
    )
    await uvicorn.Server(config).serve()


def main() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("请在本机交互终端运行。")
    chat = input("测试群 ID（oc_ 开头）：").strip()
    if not re.fullmatch(r"oc_[a-zA-Z0-9_-]+", chat):
        raise SystemExit("群 ID 格式不正确，未发送。")
    if input(f"向 {chat} 发送并更新一张开发演练卡片？输入 YES 确认：") != "YES":
        return
    password = getpass.getpass(
        "设置本次本机报告页临时口令（至少 8 位英文或数字，不要使用飞书密钥）："
    )
    if not re.fullmatch(r"[a-zA-Z0-9]{8,}", password):
        raise SystemExit("临时口令格式不正确，未发送。")
    with httpx.Client(base_url="https://open.feishu.cn", trust_env=False, timeout=10) as client:
        authorize(
            client, getpass.getpass("App ID：").strip(), getpass.getpass("App Secret：").strip()
        )
        asyncio.run(run(TestBot(client, chat), password))


if __name__ == "__main__":
    main()
