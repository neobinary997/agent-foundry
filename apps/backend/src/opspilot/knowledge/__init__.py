"""Read only the runbooks configured for the current target."""

from collections.abc import Mapping

from pydantic import BaseModel

from opspilot.config.catalog import Name
from opspilot.runtime import Observation, Tool, ToolError


class RunbookQuery(BaseModel):
    topic: Name


def retrieval(runbooks: Mapping[str, str]) -> Tool[RunbookQuery]:
    async def read(query: RunbookQuery) -> Observation:
        if query.topic not in runbooks:
            raise ToolError("unknown runbook")
        return Observation(
            summary=f"Guidance only: {runbooks[query.topic]}", data={"purpose": "查阅排查手册"}
        )

    return Tool(RunbookQuery, read)
