"""Wrap MCP protocol details and translate provider failures to tool errors."""

from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager

from mcp import ClientSession as ClientSession
from mcp import McpError, types
from mcp.server import Server
from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import BaseModel, JsonValue, ValidationError

from opspilot.runtime import ToolError

type ToolList = list[types.Tool]


def describe(models: Mapping[str, type[BaseModel]]) -> ToolList:
    return [
        types.Tool(
            name=name,
            inputSchema=model.model_json_schema(),
            annotations=types.ToolAnnotations(readOnlyHint=True),
        )
        for name, model in models.items()
    ]


def connect(
    describe_tools: Callable[[], Awaitable[ToolList]],
    call: Callable[[str, dict[str, JsonValue]], Awaitable[dict[str, JsonValue]]],
) -> AbstractAsyncContextManager[ClientSession]:
    server: Server[None] = Server("diagnostic-snapshot")
    register: Callable[[], Callable[[Callable[[], Awaitable[ToolList]]], object]] = (
        server.list_tools
    )
    register()(describe_tools)
    server.call_tool()(call)
    return create_connected_server_and_client_session(server)


async def request[T: BaseModel](
    client: ClientSession, name: str, params: dict[str, JsonValue], model: type[T]
) -> T:
    try:
        response = await client.call_tool(name, params)
        if response.isError or response.structuredContent is None:
            raise ToolError("MCP rejected query")
        return model.model_validate(response.structuredContent)
    except (McpError, ValidationError):
        raise ToolError("invalid MCP response") from None
