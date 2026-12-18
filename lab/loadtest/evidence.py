import json
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import urlopen


def fetch(port, path, **params):
    with urlopen(f"http://127.0.0.1:{port}/{path}?" + urlencode(params), timeout=4) as response:
        return response.read().decode()


def events(start_ns, end_ns):
    query = '{service="orders",instance="orders-1"}'
    data = json.loads(
        fetch(13100, "loki/api/v1/query_range", query=query, start=start_ns, end=end_ns, limit=2000)
    )
    return [json.loads(line) for stream in data["data"]["result"] for _, line in stream["values"]]


def correlate(lines, service, instance, start, end):
    requests = {}
    unlinked = []
    for line in lines:
        if (line["service"], line["instance"]) != (service, instance):
            continue
        if (
            not datetime.fromisoformat(start)
            <= datetime.fromisoformat(line["timestamp"])
            < datetime.fromisoformat(end)
        ):
            continue
        if line.get("request_id"):
            requests.setdefault(line["request_id"], []).append(line)
        else:
            unlinked.append(line)
    return requests, unlinked
