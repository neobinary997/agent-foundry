import json
from http.server import BaseHTTPRequestHandler


def respond(handler: BaseHTTPRequestHandler, failing: bool, *, commentary: bool = False) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Cache-Control", "no-cache")
    handler.end_headers()
    response = {
        "id": "resp_test",
        "object": "response",
        "status": "completed",
        "output": [],
        "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
    }
    item = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": "合成报告", "annotations": []}],
    }

    def send(kind: str, data: dict[str, object]) -> None:
        payload = json.dumps({"type": kind, **data}, ensure_ascii=False)
        handler.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
        handler.wfile.flush()

    send("response.created", {"response": {**response, "status": "in_progress"}})
    if commentary:
        progress = {
            **item,
            "id": "msg_progress",
            "phase": "commentary",
            "content": [{"type": "output_text", "text": "处理中", "annotations": []}],
        }
        send(
            "response.output_item.added",
            {"output_index": 0, "item": {**progress, "content": [], "status": "in_progress"}},
        )
        send(
            "response.output_text.delta",
            {"item_id": "msg_progress", "output_index": 0, "content_index": 0, "delta": "处理中"},
        )
        send("response.output_item.done", {"output_index": 0, "item": progress})
        item["phase"] = "final_answer"
    send(
        "response.output_item.added",
        {"output_index": int(commentary), "item": {**item, "content": [], "status": "in_progress"}},
    )
    for delta in ("合成", "报告"):
        send(
            "response.output_text.delta",
            {
                "item_id": "msg_test",
                "output_index": int(commentary),
                "content_index": 0,
                "delta": delta,
            },
        )
        if failing:
            send(
                "response.failed",
                {
                    "response": {
                        **response,
                        "status": "failed",
                        "error": {"code": "server_error", "message": "synthetic failure"},
                    }
                },
            )
            return
    send("response.output_item.done", {"output_index": int(commentary), "item": item})
    send(
        "response.completed",
        {"response": {**response, "output": [progress, item] if commentary else [item]}},
    )
