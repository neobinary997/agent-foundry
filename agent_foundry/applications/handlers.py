from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Handler:
    prepare: Callable[[str], str]
    verify: Callable[[str], str]
    required_capabilities: frozenset[str] = frozenset()


class HandlerRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def register(self, revision: str, handler: Handler) -> None:
        if not isinstance(revision, str) or not revision.strip() or revision in self._handlers:
            raise ValueError("处理器修订为空或已登记")
        if (
            not isinstance(handler, Handler)
            or not callable(handler.prepare)
            or not callable(handler.verify)
        ):
            raise ValueError("处理器须提供可调用的预处理和核验函数")
        if not isinstance(handler.required_capabilities, frozenset) or not all(
            isinstance(name, str) and name.strip() for name in handler.required_capabilities
        ):
            raise ValueError("处理器能力要求须为不可变的能力名集合")
        self._handlers[revision] = handler

    def resolve(self, revision: str) -> Handler:
        return self._handlers[revision]

    def prepare(self, revision: str, message: str) -> str:
        return self.resolve(revision).prepare(message)

    def verify(self, revision: str, reply: str) -> str:
        return self.resolve(revision).verify(reply)

    def requirements(self, revision: str) -> frozenset[str] | None:
        handler = self._handlers.get(revision)
        return handler.required_capabilities if handler is not None else None
