"""Compose one local API and a single durable alert coordinator."""

from contextlib import AsyncExitStack
from functools import partial

import httpx
from fastapi import FastAPI, HTTPException
from openai import AsyncOpenAI
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from .agent.investigator import offline
from .alerts.application import create_app
from .alerts.pipeline import Pipeline
from .config import Settings
from .config.catalog import DEFAULT_SERVICE
from .infrastructure import run_sync
from .migrations.runner import require_current
from .models.openai import OpenAIModel
from .notifications.dispatch import Card, DeliveryError, Transport
from .notifications.feishu import DevelopmentBot
from .runtime.loop import Model
from .sessions import Identity
from .tools.lab import load


class LocalOnly:
    def send(self, key: str, message_id: str | None, card: Card) -> str:
        return f"local-{key}"


def database(settings: Settings, stack: AsyncExitStack) -> Engine:
    # Separate offline delivery IDs from live cards across restarts.
    schema = "opspilot_dev" if settings.feishu_enabled else "opspilot_local"
    engine = create_engine(
        settings.database_url.get_secret_value(),
        execution_options={"schema_translate_map": {None: schema}},
        hide_parameters=True,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    stack.push_async_callback(run_sync, engine.dispose)
    try:
        with engine.begin() as connection:
            require_current(connection)
    except SQLAlchemyError:
        raise RuntimeError("DATABASE_URL: cannot verify database revision") from None
    return engine


async def build_app(settings: Settings, stack: AsyncExitStack) -> FastAPI:
    engine = await run_sync(database, settings, stack)
    model: Model = offline
    if settings.llm_mode == "openai":
        http = await stack.enter_async_context(httpx.AsyncClient(trust_env=False))
        client = AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url.get_secret_value(),
            timeout=settings.llm_timeout,
            http_client=http,
            max_retries=0,
        )
        model = OpenAIModel(client, settings.llm_model)

    transports: dict[str, Transport] = {
        entry.receiver: LocalOnly() for entry in settings.catalog.entries
    }
    if settings.feishu_enabled:
        for receiver in transports:
            chat_id = settings.feishu_receivers.get(
                receiver, settings.feishu_chat_id if receiver == DEFAULT_SERVICE.receiver else None
            )
            if not chat_id or not chat_id.get_secret_value().strip():
                raise ValueError("missing configured receiver")
            session = stack.enter_context(
                httpx.Client(base_url="https://open.feishu.cn", trust_env=False)
            )
            bot = DevelopmentBot(session, chat_id.get_secret_value())
            try:
                await run_sync(
                    bot.authorize,
                    settings.feishu_app_id.get_secret_value(),
                    settings.feishu_app_secret.get_secret_value(),
                )
            except (httpx.HTTPError, DeliveryError):
                raise RuntimeError(
                    "FEISHU_APP_ID / FEISHU_APP_SECRET: authorization failed"
                ) from None
            transports[receiver] = bot
    pipeline = await run_sync(
        Pipeline,
        engine,
        transports,
        catalog=settings.catalog,
        subject="developer",
        limits=settings.diagnosis_limits,
        base_url=settings.app_base_url,
        model=model,
        loader=partial(
            load,
            catalog=settings.catalog,
            prometheus_url=settings.prometheus_url,
            loki_url=settings.loki_url,
        ),
    )
    identities = {
        settings.report_access_token.get_secret_value(): Identity(
            "developer",
            "local",
            frozenset(entry.target.service for entry in settings.catalog.entries),
        )
    }
    app = create_app(pipeline, settings.alert_webhook_secret.get_secret_value(), identities)

    @app.get("/ready")
    def ready() -> dict[str, str]:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            raise HTTPException(503, "database unavailable") from None
        return {"status": "ready", "model": settings.llm_mode}

    return app
