"""Shared execution boundary for blocking transactions and safe diagnostic events."""

import asyncio
import logging
import re
from collections.abc import Callable
from time import monotonic
from typing import Literal

LOG = logging.getLogger("uvicorn.error.opspilot")
type Category = Literal["dependency", "conflict", "lease_lost", "validation", "budget", "internal"]


def log_event(
    key: str,
    stage: str,
    *,
    service: str = "unassigned",
    since: float | None = None,
    error: Category | None = None,
) -> None:
    fields = {
        "diagnosis_id": key if re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", key) else "unassigned",
        "service": service if re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", service) else "unassigned",
        "stage": stage,
        "duration_ms": int((monotonic() - since) * 1000) if since is not None else 0,
        "error_category": error,
    }
    LOG.log(
        logging.WARNING if error else logging.INFO,
        "service=%(service)s diagnosis=%(diagnosis_id)s stage=%(stage)s duration_ms=%(duration_ms)s error=%(error_category)s",
        fields,
        extra=fields,
    )


async def run_sync[**P, T](operation: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    # Cancellation cannot stop a running SQL transaction. Keep the coordinator
    # lock and mutable checkpoint until its thread has committed or rolled back.
    task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise
