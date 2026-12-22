import json
import os
from collections.abc import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent_foundry.framework.interfaces.channels import ChannelInstance, ChannelStore


class CredentialUnavailable(RuntimeError):
    def __init__(self) -> None:
        super().__init__("渠道凭据不可用")


def _binding(instance: ChannelInstance) -> bytes:
    # 绑定不可变归属和引用，拒绝将另一实例或上一版密文换入当前记录。
    return json.dumps(
        (
            instance.scope,
            instance.instance_id,
            instance.channel,
            instance.application_id,
            instance.credential_ref.hex,
        )
    ).encode()


class ChannelCredentials:
    """仅由宿主注入部署密钥。管理读取不经过解密入口。"""

    def __init__(self, key: bytes | None) -> None:
        self._cipher = AESGCM(key) if isinstance(key, bytes) and len(key) == 32 else None

    def save(
        self, store: ChannelStore, instance: ChannelInstance, credentials: Mapping[str, str]
    ) -> None:
        if self._cipher is None:
            raise CredentialUnavailable()
        nonce = os.urandom(12)
        payload = json.dumps(dict(credentials)).encode()
        ciphertext = self._cipher.encrypt(nonce, payload, _binding(instance))
        store.save_credential(instance.credential_ref, nonce + ciphertext)

    def load(self, store: ChannelStore, instance: ChannelInstance) -> dict[str, str]:
        payload = store.get_credential(instance.credential_ref)
        if self._cipher is None or not payload:
            raise CredentialUnavailable()
        try:
            values = json.loads(
                self._cipher.decrypt(payload[:12], payload[12:], _binding(instance))
            )
        except (InvalidTag, ValueError, TypeError):
            # 离开异常处理块后再抛出，避免异常链保留原始载荷。
            values = None
        if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
            raise CredentialUnavailable()
        return values
