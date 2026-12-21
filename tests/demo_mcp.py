"""仅供离线验证的 stdio MCP 服务，不连接数据库。"""

import json
import sys
from pathlib import Path

SNAPSHOT = "active=10 capacity=10 waiting=3"


def respond(method, params, logfile=None):
    if method == "initialize":
        return {
            "protocolVersion": params["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "demo", "version": "1.0"},
        }
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": "pool_snapshot",
                    "description": "Read a synthetic connection pool snapshot",
                    "inputSchema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    "annotations": {
                        "readOnlyHint": True,
                        "destructiveHint": False,
                        "openWorldHint": False,
                    },
                }
            ]
        }
    if method == "tools/call" and logfile is not None:
        with logfile.open("a") as output:
            print(params.get("name"), file=output)
    if method == "tools/call" and params.get("name") == "pool_snapshot":
        return {"content": [{"type": "text", "text": SNAPSHOT}]}
    if method == "ping":
        return {}
    return None


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        logfile = Path(sys.argv[1]) if len(sys.argv) > 1 else None
        result = respond(request["method"], request.get("params", {}), logfile)
        response = {"jsonrpc": "2.0", "id": request["id"]}
        if result is None:
            response["error"] = {"code": -32601, "message": "Unknown method or tool"}
        else:
            response["result"] = result
        print(json.dumps(response), flush=True)
