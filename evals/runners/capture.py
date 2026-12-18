"""Collect independent orders windows in the local lab, never run a diagnosis."""

import argparse
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import SystemRandom
from secrets import token_hex
from typing import Literal

from opspilot.diagnosis.lab import load
from opspilot.diagnosis.models import Snapshot, Window, safe_event
from pydantic.dataclasses import dataclass

from evals.runners.provenance import record_source
from evals.scoring.contracts import Frame, Pair, Sample, Scenario
from lab.loadtest.orders import request
from lab.scenarios.control import LAB, inject

type Mode = Literal["normal", "hold", "sql", "downstream"]
type Omission = Literal["", "events", "pool_logs", "pool", "baseline_sql"]


@dataclass(frozen=True)
class Plan:
    scenario: Scenario
    mode: Mode
    seconds: int
    rate: int
    baseline: Literal["sql", "normal"] = "normal"
    omit: Omission = ""


def plans() -> list[Plan]:
    standard: tuple[tuple[Scenario, Mode], ...] = (
        (Scenario.NORMAL, "normal"),
        (Scenario.POOL, "hold"),
        (Scenario.DOWNSTREAM, "downstream"),
    )
    cases = [
        Plan(scenario, mode, 9 + i % 3, 15 + i) for scenario, mode in standard for i in range(6)
    ]
    sql: tuple[tuple[int, int, Literal["normal", "sql"]], ...] = (
        (9, 1, "normal"),
        (11, 2, "normal"),
        (10, 2, "sql"),
        (20, 2, "sql"),
        (21, 2, "normal"),
        (22, 2, "normal"),
    )
    cases.extend(Plan(Scenario.SQL, "sql", seconds, rate, base) for seconds, rate, base in sql)
    missing: tuple[tuple[Mode, Omission], ...] = (
        ("downstream", "events"),
        ("sql", "events"),
        ("hold", "pool_logs"),
        ("hold", "events"),
        ("sql", "baseline_sql"),
        ("downstream", "pool"),
    )
    cases.extend(
        Plan(Scenario.MISSING, mode, 9 + i % 3, 2 if mode == "sql" else 16 + i, omit=omit)
        for i, (mode, omit) in enumerate(missing)
    )
    return cases


def make_sample(baseline: Snapshot, incident: Snapshot) -> Sample:
    ids: dict[str, str] = {}

    def clean(row: Snapshot) -> Frame:
        frame = Frame.model_validate(row.model_dump())
        frame.events = [safe_event(e) for e in row.events]
        for event in frame.events:
            key = event.get("request_id")
            if isinstance(key, str):
                event["request_id"] = ids.setdefault(key, token_hex(16))
        return frame

    return Sample(
        version=1,
        case_id=token_hex(16),
        clock=incident.end,
        question="订单服务当前是否异常？请指出阻塞点、依据和下一步检查。",
        pair=Pair(baseline=clean(baseline), incident=clean(incident)),
    )


def omit_evidence(pair: Pair, omit: Omission) -> None:
    row = pair.incident
    if omit in ("events", "pool_logs"):
        row.events = []
        row.tool_errors["search_logs"] = "denied"
    if omit in ("pool", "pool_logs"):
        row.active = row.max = row.pending = row.timeouts = row.wait_ms = row.acquire = None
        row.tool_errors["inspect_pool"] = "denied"
    if omit == "baseline_sql":
        pair.baseline.sql_p95 = []
        pair.baseline.sql = None


def drive(mode: Mode, seconds: int, rate: int, end: datetime) -> int:
    if mode != "normal":
        inject(mode, seconds, confirm=True)
    with ThreadPoolExecutor(24) as pool:
        jobs = []
        for i in range((seconds - 2) * rate):
            delay = end.timestamp() - seconds + 0.35 + i / rate - time.time()
            time.sleep(max(0, delay))
            jobs.append(pool.submit(request))
        responses = [j.result() for j in jobs]
    delay = end.timestamp() - time.time()
    if delay < 0:
        raise RuntimeError("traffic exceeded window")
    time.sleep(delay)
    return len(responses)


async def read_pair(start: datetime, middle: datetime, end: datetime) -> tuple[Snapshot, Snapshot]:
    a, b = await asyncio.gather(
        *(
            load(Window(start=x, end=y), prometheus_url="http://127.0.0.1:29090")
            for x, y in ((start, middle), (middle, end))
        )
    )
    return a, b


def capture(plan: Plan, directory: Path) -> None:
    start = datetime.now(UTC)
    middle = start + timedelta(seconds=plan.seconds)
    end = middle + timedelta(seconds=plan.seconds)
    try:
        n = drive(plan.baseline, plan.seconds, plan.rate if plan.baseline == "sql" else 17, middle)
        m = drive(plan.mode, plan.seconds, plan.rate, end)
    finally:
        inject("reset", confirm=True)
    time.sleep(2)
    a, b = asyncio.run(read_pair(start, middle, end))
    if any(
        row.tool_errors or row.requests != count or row.max is None
        for row, count in ((a, n), (b, m))
    ):
        raise RuntimeError("unverified telemetry coverage")
    sample = make_sample(a, b)
    omit_evidence(sample.pair, plan.omit)
    record = {"plan": asdict(plan), "sample": sample.model_dump(mode="json"), "requests": [n, m]}
    with (directory / f"{sample.case_id}.json").open("x") as out:
        json.dump(record, out, ensure_ascii=False)


def collect(directory: Path) -> None:
    directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.mkdir(mode=0o700, exist_ok=True)
    record_source(directory.parent)
    cases = plans()
    done = [Plan(**json.loads(f.read_text())["plan"]) for f in directory.glob("*.json")]
    for item in done:
        cases.remove(item)
    SystemRandom().shuffle(cases)
    for i, plan in enumerate(cases, len(done) + 1):
        capture(plan, directory)
        print(f"{i}/30", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-dev", action="store_true", required=True)
    parser.parse_args()
    collect(LAB / "blind-26" / "private" / "captures")
