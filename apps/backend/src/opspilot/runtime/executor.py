import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from typing import Literal, Protocol

from pydantic import BaseModel, JsonValue, ValidationError

from .state import Call, Observation, Result


class ToolError(Exception):
    """Non-retryable tool failure."""


@dataclass(frozen=True)
class Query:
    key: str
    invoke: Callable[[], Awaitable[Observation]]


class RegisteredTool(Protocol):
    def schema(self) -> dict[str, JsonValue]: ...
    def prepare(self, call: Call) -> Query | None: ...


@dataclass(frozen=True)
class Tool[A: BaseModel]:
    arguments: type[A]
    execute: Callable[[A], Awaitable[Observation]]

    def schema(self) -> dict[str, JsonValue]:
        return self.arguments.model_json_schema()

    def prepare(self, call: Call) -> Query | None:
        if set(call.arguments) - self.arguments.model_fields.keys():
            return None
        try:
            args = self.arguments.model_validate(call.arguments, strict=True)
        except ValidationError:
            return None
        return Query(call.name + ":" + args.model_dump_json(), lambda: self.execute(args))


async def invoke(call: Call, query: Query, tool_timeout: float) -> tuple[Result, int, bool]:
    start = monotonic()
    retry = False

    def result(
        status: Literal["success", "error", "timeout"], observation: Observation | None = None
    ) -> Result:
        return Result(id=call.id, name=call.name, status=status, observation=observation)

    try:
        async with asyncio.timeout(tool_timeout):
            response = result("success", await query.invoke())
    except TimeoutError:
        response = result("timeout")
        retry = True
    except ConnectionError:
        response = result("error")
        retry = True
    except ToolError:
        response = result("error")
    return response, int(1000 * (monotonic() - start)), retry
