from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from agent_foundry.framework.agents import Draft, DraftAgent, SessionAgent
from agent_foundry.framework.agents.registry import DraftConfigurationError, DraftNotFound
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.execution.access import RunInterrupted
from agent_foundry.framework.execution.submission import QueueClosed, RunHandle
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable
from agent_foundry.framework.interfaces.submission import (
    CapacityExceeded,
    RunStatus,
    RunView,
    SessionConflict,
)


@dataclass(frozen=True, slots=True)
class DebugSubmission:
    request_id: str
    session_id: str
    run_id: str


@dataclass(frozen=True, slots=True)
class DebugResult:
    request_id: str
    session_id: str
    run_id: str
    status: RunStatus
    reason: str | None
    reply: str | None = field(repr=False)


class DebugRejected(Exception):
    def __init__(self, request_id: str, reason: str) -> None:
        self.request_id = request_id
        self.reason = reason
        super().__init__(reason)


@contextmanager
def _debug_operation(context: CallContext) -> Iterator[None]:
    try:
        yield
    except DraftConfigurationError as error:
        raise DebugRejected(context.request_id, error.reason) from None
    except PermissionError:
        raise DebugRejected(context.request_id, "access_denied") from None
    except DraftNotFound:
        raise DebugRejected(context.request_id, "draft_unavailable") from None
    except NativeHistoryUnavailable:
        raise DebugRejected(context.request_id, "history_unavailable") from None
    except CapacityExceeded:
        raise DebugRejected(context.request_id, "capacity_exceeded") from None
    except SessionConflict:
        raise DebugRejected(context.request_id, "session_conflict") from None
    except QueueClosed:
        raise DebugRejected(context.request_id, "queue_closed") from None
    except RunInterrupted:
        raise DebugRejected(context.request_id, "run_interrupted") from None


class DebugService:
    def __init__(
        self,
        draft_agent: Callable[[Draft, CallContext], DraftAgent],
        session_agent: Callable[[str, CallContext], SessionAgent],
        wait: Callable[[str, CallContext], Awaitable[RunView]],
    ) -> None:
        self._draft_agent = draft_agent
        self._session_agent = session_agent
        self._wait = wait

    @staticmethod
    def _submission(context: CallContext, handle: RunHandle) -> DebugSubmission:
        return DebugSubmission(context.request_id, handle.session_id, handle.id)

    async def submit(
        self,
        context: CallContext,
        agent_id: str,
        version: int,
        message: str,
        *,
        require_reply: bool = False,
    ) -> DebugSubmission:
        with _debug_operation(context):
            agent = self._draft_agent(Draft(agent_id, version), context)
            handle = await agent.execute(message, context, require_reply=require_reply)
        return self._submission(context, handle)

    async def resume(
        self,
        context: CallContext,
        session_id: str,
        message: str,
        *,
        require_reply: bool = False,
    ) -> DebugSubmission:
        with _debug_operation(context):
            agent = self._session_agent(session_id, context)
            handle = await agent.resume(session_id, message, context, require_reply=require_reply)
        return self._submission(context, handle)

    async def wait(self, context: CallContext, run_id: str) -> DebugResult:
        with _debug_operation(context):
            run = await self._wait(run_id, context)
        return DebugResult(
            run.request_id,
            run.session_id,
            run.run_id,
            run.status,
            str(run.error_code) if run.error_code else None,
            run.reply,
        )
