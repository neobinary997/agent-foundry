"""Read-only HTTP transport. Only fixed local development addresses are allowed."""

import asyncio
import os
from typing import Literal

import httpx


async def fetch(
    client: httpx.AsyncClient, url: str, params: dict[str, str]
) -> tuple[object, Literal["timeout", "denied", "error"] | None]:
    try:
        response = await client.get(url, params=params)
        if response.status_code in (401, 403):
            return [], "denied"
        response.raise_for_status()
        payload = response.json()
    except httpx.TimeoutException:
        return [], "timeout"
    except (httpx.HTTPError, ValueError):
        return [], "error"
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return [], "error"
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("result"), list):
        return [], "error"
    return data["result"], None


type Response = tuple[object, Literal["timeout", "denied", "error"] | None]


async def collect(
    metrics: dict[str, str], logs: dict[str, str], *, prometheus_url: str | None, loki_url: str
) -> tuple[Response, Response]:
    port = os.environ.get("OPSPILOT_LAB_PROMETHEUS_PORT", "19090")
    prometheus_url = prometheus_url or f"http://127.0.0.1:{port}"
    if (
        prometheus_url not in ("http://127.0.0.1:19090", "http://127.0.0.1:29090")
        or loki_url != "http://127.0.0.1:13100"
    ):
        raise ValueError("unsupported lab Prometheus port")
    async with httpx.AsyncClient(trust_env=False, timeout=4) as client:
        matrix, streams = await asyncio.gather(
            fetch(client, f"{prometheus_url}/api/v1/query", metrics),
            fetch(client, f"{loki_url}/loki/api/v1/query_range", logs),
        )
        return matrix, streams
