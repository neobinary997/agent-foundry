"""Replay the #1 development snapshot without a network, credentials or injected truth."""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from opspilot.runtime import (
    Call,
    Context,
    Decision,
    Observation,
    Result,
    Runtime,
    Task,
    Tool,
    Verdict,
)
from pydantic import BaseModel, ConfigDict

SNAPSHOT = Path(__file__).resolve().parents[1] / "datasets/dev/orders.jsonl"


class OrdersQuery(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    service: Literal["orders"]


async def replay() -> dict[str, object]:
    window = json.loads(SNAPSHOT.read_text().splitlines()[1])
    facts: list[str] = []

    async def pool_metrics(query: OrdersQuery) -> Observation:
        return Observation(
            summary=f"timeouts={window['timeouts']:g}", evidence_refs=("orders:2:pool",)
        )

    async def sample_logs(query: OrdersQuery) -> Observation:
        pool = next(
            e for e in window["events"] if e["event"] == "pool" and e["service"] == query.service
        )
        return Observation(summary=f"pool_wait_ms={pool['ms']}", evidence_refs=("orders:2:sample",))

    async def scripted_model(context: Context, max_tokens: int) -> Decision:
        # Synthetic token counts exercise accounting without requiring a live model.
        calls: tuple[Call, ...] = ()
        if not context.results:
            calls = (Call(id="metrics", name="pool_metrics", arguments={"service": "orders"}),)
        else:
            latest = context.results[-1]
            if latest.observation is None:
                raise RuntimeError(f"Replay tool failed: {latest.status}")
            facts.append(latest.observation.summary)
            if "核对请求样例" in context.pending_checks:
                calls = (Call(id="sample", name="sample_logs", arguments={"service": "orders"}),)
        return Decision(calls=calls, input_tokens=80, output_tokens=20)

    def policy(context: Context, results: tuple[Result, ...]) -> Verdict:
        needs_logs = any(
            result.id == "metrics"
            and result.observation is not None
            and result.observation.summary != "timeouts=0"
            for result in results
        )
        return Verdict(
            progress=any(r.observation and not r.cached for r in results),
            pending_checks=("核对请求样例",) if needs_logs else (),
        )

    tools = {
        "pool_metrics": Tool(OrdersQuery, pool_metrics),
        "sample_logs": Tool(OrdersQuery, sample_logs),
    }
    task = Task(
        diagnosis_id="offline-orders-2",
        service="orders",
        start=datetime.fromisoformat(window["start"]),
        end=datetime.fromisoformat(window["end"]),
        objective="复核订单服务连接等待",
    )
    state = await Runtime(scripted_model, tools, policy).run(task)
    return {
        "source": "orders.jsonl:2",
        "simulated_usage": True,
        "stop_reason": state.stop_reason,
        "evidence_refs": state.evidence_refs,
        "facts": facts,
        "events": [event.model_dump(mode="json") for event in state.events],
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(replay()), ensure_ascii=False, indent=2))
