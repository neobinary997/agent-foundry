import asyncio
from contextlib import AsyncExitStack
from urllib.parse import urlsplit

import uvicorn

from .bootstrap import build_app
from .config import Settings, read_settings


async def serve(settings: Settings) -> None:
    async with AsyncExitStack() as stack:
        app = await build_app(settings, stack)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=urlsplit(settings.app_base_url).port or 18090,
                access_log=False,
                lifespan="on",
                proxy_headers=False,
            )
        )
        await server.serve()
        if not server.started:
            raise SystemExit("服务启动失败")


def main() -> None:
    asyncio.run(serve(read_settings()))
