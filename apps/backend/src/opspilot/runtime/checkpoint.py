from typing import Protocol

from .state import State


class CheckpointStore(Protocol):
    async def load(self, diagnosis_id: str) -> State | None: ...
    async def save(self, state: State) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self.snapshots: dict[str, str] = {}

    async def load(self, diagnosis_id: str) -> State | None:
        data = self.snapshots.get(diagnosis_id)
        return State.model_validate_json(data) if data else None

    async def save(self, state: State) -> None:
        self.snapshots[state.task.diagnosis_id] = state.model_dump_json()
