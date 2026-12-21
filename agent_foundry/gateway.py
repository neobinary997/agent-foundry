"""Per-execution MCP endpoint. Only discovery and authorized tool calls reach upstream."""

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from dataclasses import dataclass
from tempfile import TemporaryDirectory

import h11
from mcp import Client, StdioServerParameters

from .authorization import Access
from .mcp import HttpServer, Server, StdioServer
from .runtime import AgentError


@dataclass(frozen=True)
class _Route:
    client: Client
    access: Access
    name: str
    tools: tuple[str, ...]

    def allowed(self, name: str) -> bool:
        return name in self.tools and name in self.access.tools.get(self.name, ())

    async def dispatch(self, method: str, params: dict[str, object]) -> dict[str, object]:
        if method == "initialize":
            return {
                "protocolVersion": params["protocolVersion"],
                "serverInfo": {"name": self.name, "version": "1"},
                "capabilities": {"tools": {}},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            cursor = params.get("cursor")
            page = await self.client.list_tools(cursor=cursor if isinstance(cursor, str) else None)
            result = page.model_dump(mode="json", by_alias=True, exclude_none=True)
            result["tools"] = [tool for tool in result["tools"] if self.allowed(tool["name"])]
            return result
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments", {})
            if isinstance(name, str) and isinstance(args, dict) and self.allowed(name):
                reply = await self.client.call_tool(name, args)
                if self.allowed(name):
                    return reply.model_dump(mode="json", by_alias=True, exclude_none=True)
        raise PermissionError("未授权的 MCP 请求")


async def _request(
    reader: asyncio.StreamReader, routes: dict[bytes, _Route], conn: h11.Connection
) -> tuple[int, object]:
    route = None
    body = bytearray()
    while True:
        event = conn.next_event()
        if event is h11.NEED_DATA:
            conn.receive_data(await reader.read(65536))
        elif isinstance(event, h11.Request):
            route = routes.get(event.target)
            if route is None or b"origin" in dict(event.headers):
                return 403, None
            if event.method != b"POST":
                return 405, None
        elif isinstance(event, h11.Data):
            body.extend(event.data)
            if len(body) > 1024 * 1024:
                return 413, None
        elif isinstance(event, h11.EndOfMessage):
            break
        else:
            return 400, None
    data = json.loads(body)
    if route is None or not isinstance(data, dict) or data.get("jsonrpc") != "2.0":
        return 400, None
    if "id" not in data:
        return 202, None
    response = {"jsonrpc": "2.0", "id": data["id"]}
    try:
        response["result"] = await route.dispatch(data["method"], data.get("params", {}))
    except PermissionError:
        response["error"] = {"code": -32601, "message": "Tool unavailable"}
    except Exception:
        # Upstream transport exceptions can include URLs, arguments and server responses.
        response["error"] = {"code": -32603, "message": "MCP request failed"}
    return 200, response


async def _serve(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, routes: dict[bytes, _Route]
) -> None:
    conn = h11.Connection(h11.SERVER)
    try:
        try:
            status, result = await _request(reader, routes, conn)
        except (ValueError, h11.RemoteProtocolError, RecursionError):
            status, result = 400, None
        body = json.dumps(result).encode() if result is not None else b""
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"connection", b"close"),
        ]
        for frame in (
            h11.Response(status_code=status, headers=headers),
            h11.Data(data=body),
            h11.EndOfMessage(),
        ):
            writer.write(conn.send(frame) or b"")
        await writer.drain()
    except ConnectionError:
        return
    finally:
        writer.close()


@asynccontextmanager
async def authorized_servers(
    servers: tuple[Server, ...], access: Access
) -> AsyncIterator[tuple[HttpServer, ...]]:
    routes: dict[bytes, _Route] = {}
    pending: set[asyncio.Task[None]] = set()

    def connect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.create_task(_serve(reader, writer, routes))
        pending.add(task)
        task.add_done_callback(pending.discard)

    # Close MCP transports independently so their task groups cannot wrap caller failures.
    async with aclosing(AsyncExitStack()) as stack:
        grants = access.tools
        for server in servers:
            allowed = tuple(t for t in server.tools if t in grants.get(server.name, ()))
            if not allowed:
                continue
            if isinstance(server, StdioServer):
                home = stack.enter_context(TemporaryDirectory())
                client = Client(
                    StdioServerParameters(
                        command=server.command,
                        args=list(server.args),
                        cwd=server.cwd,
                        env={"HOME": home},
                    ),
                    mode="legacy",
                )
            else:
                client = Client(server.url, mode="legacy")
            try:
                await stack.enter_async_context(client)
            except Exception:
                raise AgentError("MCP 服务连接失败") from None
            path = b"/" + secrets.token_hex(32).encode()
            routes[path] = _Route(client, access, server.name, allowed)
        if not routes:
            yield ()
            return
        listener = await asyncio.start_server(connect, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        try:
            async with listener:
                yield tuple(
                    HttpServer(r.name, r.tools, f"http://127.0.0.1:{port}{path.decode()}")
                    for path, r in routes.items()
                )
        finally:
            routes.clear()
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
