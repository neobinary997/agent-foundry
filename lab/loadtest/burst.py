"""Check what two samples reveal about a transient pool incident."""

import argparse
import json
import time
from collections import Counter

from lab.loadtest.evidence import fetch
from lab.loadtest.replay import check_logs, load, request, sample
from lab.scenarios.control import LAB, inject


def scrape(previous=None):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        selector = '{job="orders",__name__=~"hikaricp_connections_(active|max|timeout_total)|orders_acquire_seconds_bucket"}'
        data = json.loads(fetch(19090, "api/v1/query", query=selector + "[35s]"))["data"]["result"]
        metrics = Counter()
        times = set()
        for series in data:
            timestamp, value = series["values"][-1]
            times.add(timestamp)
            labels = series["metric"]
            name = labels["__name__"]
            if "le" in labels:
                name += "_" + labels["le"]
            metrics[name] = float(value)
        if len(times) == 1 and timestamp != previous and time.time() - timestamp < 2:
            return timestamp, metrics
        time.sleep(0.25)
    raise TimeoutError("no fresh Prometheus sample")


def burst(local):
    inject("reset", confirm=not local)
    assert request()[0] == 200
    first, before = (time.time(), sample()) if local else scrape()
    start = time.time_ns()
    inject("hold", 8, confirm=not local)
    load(8)
    end = time.time_ns()
    if local:
        time.sleep(max(0, first + 15 - time.time()))
        last, after = time.time(), sample()
    else:
        last, after = scrape(first)
    assert abs(last - first - 15) < 0.5 and last > end / 1e9
    for snapshot in (before, after):
        assert snapshot["hikaricp_connections_active"] < snapshot["hikaricp_connections_max"]
    delta = after - before
    timeouts = delta["hikaricp_connections_timeout_total"]
    buckets = {k: v for k, v in delta.items() if "_bucket_" in k}
    slow = (
        buckets["orders_acquire_seconds_bucket_+Inf"]
        - buckets["orders_acquire_seconds_bucket_0.25"]
    )
    assert timeouts and slow >= timeouts
    logs = check_logs("hold", start, end, local)
    result = {
        "first_epoch": first,
        "last_epoch": last,
        "timeouts": timeouts,
        "buckets": buckets,
        "events": logs,
        "capacity": [s["hikaricp_connections_max"] for s in (before, after)],
        "active": [s["hikaricp_connections_active"] for s in (before, after)],
        "local": local,
    }
    with (LAB / "bursts.jsonl").open("a") as output:
        print(json.dumps(result), file=output)
    print(f"两端池均有余量，期间获取超时 {int(timeouts)} 次，无法确定满载时长。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    try:
        burst(parser.parse_args().local)
    finally:
        inject("reset")
