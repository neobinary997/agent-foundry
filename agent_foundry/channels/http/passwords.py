"""本机 Web 登录配置。"""

import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from pydantic import SecretStr

from agent_foundry.channels.mock_identity import Account


def hash_password(password: str) -> str:
    kdf = Argon2id(salt=os.urandom(16), length=32, iterations=3, lanes=1, memory_cost=65536)
    return kdf.derive_phc_encoded(password.encode())


def verify_password(encoded: str | None, password: SecretStr | None) -> bool:
    if not encoded or not password:
        return False
    try:
        Argon2id.verify_phc_encoded(password.get_secret_value().encode(), encoded)
    except (InvalidKey, ValueError):
        return False
    return True


def load_hashes(path: Path | None) -> dict[Account, str]:
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(
            isinstance(value, str) and value.startswith("$argon2id$") for value in data.values()
        ):
            raise ValueError
        return {Account(key): value for key, value in data.items()}
    except (OSError, ValueError):
        raise ValueError("无法读取密码配置，请核对文件和账号哈希格式") from None
