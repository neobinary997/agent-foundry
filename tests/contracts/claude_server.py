import json
from http.server import BaseHTTPRequestHandler


def respond(handler: BaseHTTPRequestHandler, failing: bool, *, usage_mode: str = "normal") -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Connection", "close")
    handler.end_headers()

    def send(event: str, data: dict[str, object]) -> None:
        handler.wfile.write(
            f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
        )
        handler.wfile.flush()

    send(
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "deepseek-flash",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {}
                if usage_mode == "missing"
                else {"input_tokens": 0 if usage_mode == "zero" else 1, "output_tokens": 0},
            },
        },
    )
    send(
        "content_block_start",
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    )
    for part in ("合成", "报告"):
        send(
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": part},
            },
        )
        if failing:
            send(
                "error",
                {"type": "error", "error": {"type": "api_error", "message": "synthetic failure"}},
            )
            return
    send("content_block_stop", {"type": "content_block_stop", "index": 0})
    send(
        "message_delta",
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {}
            if usage_mode == "missing"
            else {"output_tokens": 0 if usage_mode == "zero" else 2},
        },
    )
    send("message_stop", {"type": "message_stop"})
