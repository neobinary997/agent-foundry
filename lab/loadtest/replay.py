import argparse
import json
import math
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.error import HTTPError
from urllib.request import urlopen

from lab.loadtest.evidence import correlate, events, fetch
from lab.scenarios.control import FAULTS, LAB, inject


def request():
    start = time.monotonic()
    try:
        with urlopen("http://127.0.0.1:18080/orders/1", timeout=4) as response:
            response.read()
            status = response.status
    except HTTPError as error:
        status = error.code
    return status, round((time.monotonic() - start) * 1000, 2)


def sample():
    metrics = Counter()
    for line in fetch(18080, "actuator/prometheus").splitlines():
        if line.startswith(("orders_", "hikaricp_connections_")):
            series, value = line.split()
            key = series.split("{")[0]
            if "_bucket" in key:
                if key != "orders_acquire_seconds_bucket":
                    continue
                key += "_" + series.split('le="')[1].split('"')[0]
            metrics[key] += float(value)
    return metrics


def load(seconds):
    snapshots = []
    with ThreadPoolExecutor(20) as executor:
        start = time.monotonic()
        tasks = []
        for i in range(seconds * 10):
            time.sleep(max(0, start + i / 10 - time.monotonic()))
            tasks.append(executor.submit(request))
            if i % 3 == 1:
                snapshots.append(sample())
    return [task.result() for task in tasks], snapshots


def utc(ns):
    return datetime.fromtimestamp(ns / 1e9, UTC).isoformat()


def window(mode, local, seconds=5):
    before = sample()
    start = time.time_ns()
    if mode in FAULTS:
        inject(mode, seconds + 1, confirm=not local)
    responses, samples = load(seconds)
    time.sleep(max(0, start / 1e9 + seconds - time.time()))
    end = time.time_ns()
    after = sample()
    delta = after - before
    latencies = sorted(ms for _, ms in responses)
    result = {
        "start": utc(start),
        "end": utc(end),
        "requests": len(responses),
        "error_rate": sum(code != 200 for code, _ in responses) / len(responses),
        "p99_ms": latencies[math.ceil(len(latencies) * 0.99) - 1],
        "timeouts": delta["hikaricp_connections_timeout_total"],
    }
    for gauge in ("max", "active", "pending"):
        result[gauge] = max(s["hikaricp_connections_" + gauge] for s in samples)
    for name in ("sql", "downstream", "acquire"):
        prefix = "orders_" + name + "_seconds_"
        count = delta[prefix + "count"]
        result[name] = {
            "count": count,
            "mean_ms": round(1000 * delta[prefix + "sum"] / count, 2) if count else None,
        }
    return result, start, end


def check_logs(mode, start, end, local):
    time.sleep(0.5)
    if local:
        lines = [
            json.loads(line)
            for line in (LAB / "orders.log").read_text().splitlines()
            if line.startswith("{")
        ]
    else:
        lines = events(start, end)
    grouped, _ = correlate(lines, "orders", "orders-1", utc(start), utc(end))
    assert all(e["level"] for group in grouped.values() for e in group)
    if mode in ("normal", "recovery"):
        return next(
            group
            for group in grouped.values()
            if {"request", "downstream"} <= {e["event"] for e in group}
        )
    expected = {"hold": "pool", "sql": "slow_sql", "downstream": "downstream"}[mode]
    for group in grouped.values():
        kinds = {e["event"] for e in group}
        if not {expected, "request", "downstream"} <= kinds:
            continue
        if mode == "sql":
            return group
        timeout = any(
            e["event"] == expected
            and (e.get("timeout") is True if mode == "hold" else e.get("status") == "timeout")
            for e in group
        )
        if "exception" in kinds and timeout:
            return group
    raise AssertionError(f"missing correlated {expected} evidence")


def run(local):
    inject("reset", confirm=not local)
    assert request()[0] == 200
    path = LAB / f"windows-{time.time_ns()}.jsonl"
    print(path, flush=True)
    with path.open("x") as output:
        for cycle in range(2):
            for fault in FAULTS:
                for phase in ("normal", fault, "recovery"):
                    result, start, end = window(phase, local)
                    result["events"] = check_logs(phase, start, end, local)
                    print(json.dumps(result), file=output, flush=True)
                    print(cycle, phase, result["error_rate"], result["p99_ms"], flush=True)
                    if phase == fault:
                        time.sleep(max(0, start / 1e9 + 6 - time.time()))
                    if phase != fault:
                        assert (
                            result["error_rate"] == 0
                            and result["sql"]["count"] == result["requests"]
                        )
                    else:
                        if fault == "downstream":
                            assert result["acquire"]["count"] == 0 and result["error_rate"] == 1
                        else:
                            assert result["timeouts"] and result["pending"]
                            assert (result["sql"]["mean_ms"] >= 500) == (fault == "sql")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true", help="read stdout from .lab/orders.log")
    try:
        run(parser.parse_args().local)
    finally:
        inject("reset")
