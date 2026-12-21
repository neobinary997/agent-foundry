from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import overload

from .channels import IdentitySource, dispatch
from .framework.authorization import CallContext
from .framework.execution import RuntimeRegistry
from .framework.interfaces.storage import Storage
from .runtimes.simulated import SimulatedRuntime
from .storage.memory import MemoryStorage


class StorageBackend(StrEnum):
    MEMORY = "memory"
    SQLITE = "sqlite"
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"


class StorageUnavailable(RuntimeError):
    """所选存储后端不可用，必须拒绝启动。"""


class _UnconfiguredHost:
    def identify(self, host_context: object) -> None:
        return None


@dataclass(frozen=True, slots=True)
class Application[Host]:
    storage: Storage
    runtimes: RuntimeRegistry
    identity_source: IdentitySource[Host]

    def dispatch[Message, Result](
        self,
        host_context: Host,
        message: Message,
        handle: Callable[[CallContext, Message], Result],
    ) -> Result:
        return dispatch(self.identity_source, host_context, message, handle)


@overload
def start(
    storage: StorageBackend, *, require_persistent_audit: bool = False
) -> Application[object]: ...


@overload
def start[Host](
    storage: StorageBackend,
    *,
    require_persistent_audit: bool = False,
    identity_source: IdentitySource[Host],
) -> Application[Host]: ...


def start[Host](
    storage: StorageBackend,
    *,
    require_persistent_audit: bool = False,
    identity_source: IdentitySource[Host] | None = None,
) -> Application[Host]:
    if storage != StorageBackend.MEMORY:
        raise StorageUnavailable(f"存储后端 {storage} 尚未接入，无法启动")
    backend = MemoryStorage()
    if require_persistent_audit and not backend.persistent_audit:
        raise StorageUnavailable(f"存储后端 {storage} 不支持持久审计，无法启动")
    runtimes = RuntimeRegistry()
    runtimes.register("simulated", SimulatedRuntime())
    source = _UnconfiguredHost() if identity_source is None else identity_source
    return Application(backend, runtimes, source)
