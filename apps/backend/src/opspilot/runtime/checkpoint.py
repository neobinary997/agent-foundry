from typing import Protocol

from pydantic import ValidationError

from .state import State


class IncompatibleCheckpoint(ValueError):
    """A persisted snapshot cannot safely resume this diagnosis."""


def restore_checkpoint(data: str | None, diagnosis_id: str) -> State | None:
    if data is None:
        return None
    try:
        state = State.model_validate_json(data)
    except ValidationError as exc:
        raise IncompatibleCheckpoint("Invalid checkpoint") from exc
    if state.task.diagnosis_id != diagnosis_id:
        raise IncompatibleCheckpoint("Checkpoint belongs to a different diagnosis")
    if state.phase in ("execute", "evaluate"):
        planned = {call.id for call in state.plan}
        if not planned or len(planned) != len(state.plan) or not state.results.keys() <= planned:
            raise IncompatibleCheckpoint("Invalid checkpoint plan")
        if state.phase == "evaluate" and state.results.keys() != planned:
            raise IncompatibleCheckpoint("Missing tool results")
        if any(key != result.id for key, result in state.results.items()):
            raise IncompatibleCheckpoint("Mismatched tool result")
    return state


class CheckpointStore(Protocol):
    async def load(self, diagnosis_id: str) -> State | None: ...
    async def save(self, state: State) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self.snapshots: dict[str, str] = {}

    async def load(self, diagnosis_id: str) -> State | None:
        data = self.snapshots.get(diagnosis_id)
        return restore_checkpoint(data, diagnosis_id)

    async def save(self, state: State) -> None:
        self.snapshots[state.task.diagnosis_id] = state.model_dump_json()
