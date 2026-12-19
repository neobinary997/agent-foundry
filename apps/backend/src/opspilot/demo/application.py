"""Isolated local demo. Only a bundled, fixed snapshot can reach the public page."""

import asyncio
import hashlib
import json
import logging
import secrets
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import URL, Engine, create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateSchema

from opspilot.agent.investigator import offline
from opspilot.api.reports import render_page
from opspilot.api.sessions import session_app
from opspilot.config.catalog import DEFAULT_CATALOG
from opspilot.evidence.models import Replay, Report
from opspilot.migrations.runner import migrate, require_current
from opspilot.queue.worker import manual_runner
from opspilot.sessions import Diagnosis, Identity, SessionService, Start
from opspilot.tools.lab import load


def example(path: Path, engine: Engine, user: Identity) -> Start:
    with path.open() as source:
        pair = Replay(
            baseline=json.loads(source.readline()), incident=json.loads(source.readline())
        )
    event = hashlib.sha256(pair.model_dump_json().encode()).hexdigest()
    # Advance only after a terminal failure. Concurrent requests share one reservation.
    with engine.connect() as connection:
        latest = connection.execute(
            select(Diagnosis.request_id, Diagnosis.report)
            .where(Diagnosis.subject == user.subject, Diagnosis.event_id == event)
            .order_by(Diagnosis.request_id.desc())
            .limit(1)
        ).first()
    attempt = 0
    if latest:
        attempt = int(latest.request_id.split(":")[-1])
        if latest.report and Report.model_validate_json(latest.report).execution_status not in (
            "completed",
            "partial",
        ):
            attempt += 1
    return Start(service="orders", request_id=f"{event}:{attempt:010d}", event_id=event, pair=pair)


def create_demo(engine: Engine, path: Path, token: str) -> FastAPI:
    runner = manual_runner(DEFAULT_CATALOG, False, load, offline, None, None)
    service = SessionService(engine, runner)
    services = frozenset({"orders"})
    public = Identity("demo", "local", services)
    app = session_app(service, {token: Identity("developer", "local", services)})
    lock = asyncio.Lock()

    @app.get("/ready")
    def ready() -> dict[str, str]:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "database unavailable") from exc
        return {"status": "ready", "model": "offline"}

    @app.get("/", response_class=HTMLResponse)
    async def home() -> HTMLResponse:
        try:
            async with lock:
                data = await asyncio.to_thread(example, path, engine, public)
                record = await service.start(data, public)
        except (OSError, ValueError):
            return unavailable("开发快照无法读取，请重新构建演示镜像。")
        except SQLAlchemyError:
            return unavailable("诊断数据库暂不可用，请检查 queue-db 的健康状态后刷新。")
        if not record.report or record.report.execution_status not in ("completed", "partial"):
            return unavailable("示例诊断未完成，请检查服务日志。")
        return render_page(record.report, record.pair.incident, demo=True)

    return app


def unavailable(reason: str) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
        <title>OpsPilot · 示例暂不可用</title><h1>示例暂不可用</h1>
        <p>{reason}</p><pre>docker compose ps
docker compose logs --tail 50 api
docker compose up -d --build</pre><a href="/">重新加载</a></html>""",
        status_code=503,
    )


def main() -> None:
    directory = Path("/state")
    access = directory / "report"
    if not access.exists():
        with access.open("x") as out:
            access.chmod(0o400)
            out.write(secrets.token_hex(32))
    token = access.read_text()
    if len(token) != 64:
        raise SystemExit("Invalid demo access configuration")
    url = URL.create(
        "postgresql+psycopg",
        username="demo",
        password=Path("/db-auth/password").read_text(),
        host="queue-db",
        port=5432,
        database="queue11_dev",
    )
    engine = create_engine(
        url,
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 4},
        execution_options={"schema_translate_map": {None: "opspilot_local"}},
    )
    try:
        try:
            with engine.begin() as conn:
                conn.execute(CreateSchema("opspilot_local", if_not_exists=True))
                migrate(conn)
                require_current(conn)
        except SQLAlchemyError as exc:
            logging.error("Demo migration failed. Check docker compose ps queue-db")
            raise SystemExit(1) from exc
        uvicorn.run(
            create_demo(engine, Path("/app/orders.jsonl"), token),
            host="0.0.0.0",
            port=18090,
            proxy_headers=False,
            access_log=False,
        )
    finally:
        engine.dispose()
