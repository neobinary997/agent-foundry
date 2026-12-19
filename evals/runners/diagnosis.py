"""Verify authenticated reports against an existing local lab window."""

import argparse
import asyncio
import secrets
from datetime import datetime

import httpx
from opspilot.api.application import diagnostic_app
from opspilot.evidence.models import Window
from opspilot.sessions import Identity, metadata
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool


async def check(window: Window) -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    metadata.create_all(engine)
    key = secrets.token_hex()
    users = {key: Identity("developer", "web", frozenset({"orders"}))}
    app = diagnostic_app(engine, users, live_lab=True)
    baseline = Window(start=window.start - (window.end - window.start), end=window.start)
    data = {
        "service": "orders",
        "event_id": "lab",
        "request_id": "run",
        "pair": {
            "baseline": baseline.model_dump(mode="json"),
            "incident": window.model_dump(mode="json"),
        },
    }
    headers = {"Authorization": f"Bearer {key}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        result = await client.post("/diagnoses", json=data, headers=headers)
        record = result.raise_for_status().json()
        path = f"/diagnoses/{record['diagnosis_id']}"
        assert (await client.get(path)).status_code in (401, 403)
    restored = diagnostic_app(engine, users, live_lab=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=restored), base_url="http://test"
    ) as client:
        read = await client.get(path, headers=headers)
        assert read.raise_for_status().json() == record
    report = record["report"]
    print(window.start, window.end, report["execution_status"], report["outcome"])
    print({e["metric"]: e["value"] for e in report["evidence"] if e["phase"] == "incident"})
    for line in report["summary"].splitlines():
        if not line.startswith("观察"):
            print(line)
    engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("start", type=datetime.fromisoformat)
    parser.add_argument("end", type=datetime.fromisoformat)
    args = parser.parse_args()
    asyncio.run(check(Window(start=args.start, end=args.end)))
