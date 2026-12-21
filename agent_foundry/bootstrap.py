from enum import StrEnum


class StorageBackend(StrEnum):
    MEMORY = "memory"
    SQLITE = "sqlite"
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"


class StorageUnavailable(RuntimeError):
    """所选存储后端不可用，必须拒绝启动。"""


def start(storage: StorageBackend) -> None:
    raise StorageUnavailable(f"存储后端 {storage} 尚未接入，无法启动")
