"""Run inside the Compose API container via scripts/demo-smoke.sh."""

import argparse
import re
import sys
import time

import httpx


def verify_lab(client: httpx.Client) -> None:
    orders = "http://orders:8080"
    prom = "http://prometheus:9090/api/v1/query"
    loki = "http://loki:3100"

    def metric(query: str) -> float:
        result = (
            client.get(prom, params={"query": query}).raise_for_status().json()["data"]["result"]
        )
        return float(result[0]["value"][1]) if result else 0

    counter = 'sum(orders_acquire_seconds_count{job="orders",node="orders-1"})'
    for _ in range(60):
        try:
            if (
                client.get(orders + "/actuator/health").raise_for_status().json()["status"] == "UP"
                and client.get(loki + "/ready").is_success
                and metric('up{job="orders"}') == 1
            ):
                break
        except httpx.HTTPError:
            # The cold JVM and Loki may not yet be listening.
            pass
        time.sleep(1)
    else:
        raise RuntimeError("check docker compose logs orders prometheus loki")

    client.get(orders + "/orders/1").raise_for_status()
    time.sleep(4)
    before = metric(counter)
    start = time.time_ns()
    ids = {
        client.get(orders + "/orders/1").raise_for_status().headers["x-request-id"]
        for _ in range(3)
    }
    for _ in range(30):
        logs = (
            client.get(
                loki + "/loki/api/v1/query_range",
                params={
                    "query": '{service="orders",instance="orders-1"} | json | event="request"',
                    "start": start,
                    "end": time.time_ns(),
                },
            )
            .raise_for_status()
            .json()["data"]["result"]
        )
        found = {stream["stream"].get("request_id") for stream in logs}
        if len(ids) == 3 and ids <= found and metric(counter) - before >= 3:
            print("orders UP · Prometheus +3 · Loki 3/3", file=sys.stderr)
            return
        time.sleep(1)
    raise RuntimeError("orders traffic not confirmed by both Prometheus and Loki")


def check(*, lab: bool) -> None:
    with httpx.Client(trust_env=False, timeout=5) as client:
        url = "http://127.0.0.1:18090"
        client.get(url + "/ready").raise_for_status()
        page = client.get(url + "/", timeout=30).raise_for_status().text
        key = re.search(r"诊断编号\s+([a-f0-9-]+)", page)
        if not key or not all(
            s in page for s in ("离线固定检查", "连接获取受阻", "获取超时次数 38", "下一步建议")
        ):
            raise RuntimeError("incomplete example report")
        if client.get(url + "/reports/" + key[1]).status_code != 401:
            raise RuntimeError("private report did not require login")
        print(key[1])
        if lab:
            verify_lab(client)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lab", action="store_true")
    check(lab=parser.parse_args().lab)
