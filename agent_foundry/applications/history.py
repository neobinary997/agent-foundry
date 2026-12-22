from dataclasses import dataclass

from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.submission import (
    Message,
    RunEvent,
    SessionCursor,
    SessionPage,
)
from agent_foundry.framework.interfaces.usage import UsageRecord
from agent_foundry.framework.sessions import HistoryService, RunRecord


@dataclass(frozen=True, slots=True)
class Conversation:
    runs: tuple[RunRecord, ...]
    messages: tuple[Message, ...]
    next_after: int | None


@dataclass(frozen=True, slots=True)
class HistoryQueryService:
    history: HistoryService

    def sessions(self, context: CallContext, cursor: tuple[int, int] | None) -> SessionPage:
        return self.history.list_sessions(
            context, cursor=SessionCursor(*cursor) if cursor else None, limit=20
        )

    def recent(self, context: CallContext) -> tuple[RunRecord, ...]:
        return self.history.recent_runs(context, limit=5)

    def detail(
        self, context: CallContext, session_id: str, after: int, *, include_messages: bool
    ) -> Conversation:
        runs = self.history.list_runs(session_id, context)
        if not runs:
            raise PermissionError("无权读取会话")
        if not include_messages:
            return Conversation(runs, (), None)
        messages = self.history.list_messages(session_id, context, after_sequence=after, limit=21)
        return Conversation(
            runs, messages[:20], messages[19].sequence if len(messages) > 20 else None
        )

    def run_by_request(self, context: CallContext, request_id: str) -> RunRecord:
        return self.history.get_run_by_request(request_id, context)

    def usage(self, context: CallContext, run_id: str) -> tuple[UsageRecord, ...]:
        return self.history.list_usage(run_id, context)

    def events(
        self, context: CallContext, run_id: str, after: int
    ) -> tuple[tuple[RunEvent, ...], int | None]:
        events = self.history.list_events(run_id, context, after_sequence=after, limit=51)
        return events[:50], events[49].sequence if len(events) > 50 else None
