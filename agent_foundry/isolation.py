import os
from dataclasses import dataclass
from pathlib import Path

from .authorization import Access


@dataclass(frozen=True)
class Isolation:
    access: Access
    session_id: str
    managed_timeout: bool = False

    def __post_init__(self) -> None:
        if not self.session_id.strip():
            raise ValueError("隔离执行需要平台会话 ID")


def isolated_env(cwd: Path) -> dict[str, str]:
    # 两个 SDK 都把 env 合并到父进程环境，不能只设置 HOME；并发时也不能改 os.environ。
    env = dict.fromkeys(os.environ, "")
    env.update(HOME=str(cwd), PATH="/usr/bin:/bin", TMPDIR=str(cwd), NO_PROXY="127.0.0.1,localhost")
    return env
