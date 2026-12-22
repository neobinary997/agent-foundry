import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from uuid import uuid4

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from agent_foundry.channels.identity import ChannelHost, IdentityRejected, resolve_call_context
from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS
from agent_foundry.framework.authorization import CallContext


class FeishuRejected(PermissionError):
    def __init__(self, request_id: str | None = None) -> None:
        self.request_id = request_id or uuid4().hex
        super().__init__("feishu_event_rejected")


@dataclass(frozen=True, slots=True)
class FeishuEvent:
    app_id: str
    event_id: str
    sender_open_id: str
    chat_id: str
    message_id: str
    text: str


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise FeishuRejected()
    return value


def _string(value: object) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise FeishuRejected()
    return value


class FeishuReceiver:
    """验证飞书 HTTP 事件后才解析身份并交付单聊文本。"""

    def __init__(
        self, host: ChannelHost, *, app_id: str, encrypt_key: str, accounts: Mapping[str, str]
    ) -> None:
        if not app_id or not encrypt_key:
            raise ValueError("feishu_app_id_and_encrypt_key_required")
        self._app_id = app_id
        self._encrypt_key = encrypt_key
        self._accounts = dict(accounts)
        self._host = host

    def receive[Result](
        self,
        headers: Mapping[str, str],
        body: bytes,
        handle: Callable[[CallContext, FeishuEvent], Result],
    ) -> Result:
        try:
            verified = self._verify(headers, body)
            account = self._accounts.get(verified.sender_open_id)
            if account is None or account not in DEVELOPMENT_ACCOUNTS:
                raise FeishuRejected()
            context = resolve_call_context(self._host.identity_source, "feishu:" + account)
        except (FeishuRejected, IdentityRejected) as error:
            self._host.record_channel_denial("feishu", error.request_id, "unauthenticated")
            raise FeishuRejected(error.request_id) from None
        return handle(context, verified)

    def _verify(self, headers: Mapping[str, str], body: bytes) -> FeishuEvent:
        normalized = {key.lower(): value for key, value in headers.items()}
        timestamp = normalized.get("x-lark-request-timestamp", "")
        nonce = normalized.get("x-lark-request-nonce", "")
        signature = normalized.get("x-lark-signature", "")
        if not timestamp or not nonce or not signature:
            raise FeishuRejected()
        expected = hashlib.sha256(
            (timestamp + nonce + self._encrypt_key).encode() + body
        ).hexdigest()
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            raise FeishuRejected()
        try:
            payload = _object(json.loads(body))
            if "encrypt" in payload:
                encrypted = base64.b64decode(_string(payload["encrypt"]), validate=True)
                iv, ciphertext = encrypted[:16], encrypted[16:]
                key = hashlib.sha256(self._encrypt_key.encode()).digest()
                decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
                padded = decryptor.update(ciphertext) + decryptor.finalize()
                unpadder = padding.PKCS7(128).unpadder()
                plaintext = unpadder.update(padded) + unpadder.finalize()
                payload = _object(json.loads(plaintext))
            header = _object(payload.get("header"))
            event = _object(payload.get("event"))
            sender = _object(event.get("sender"))
            sender_id = _object(sender.get("sender_id"))
            message = _object(event.get("message"))
            if (
                payload.get("schema") != "2.0"
                or header.get("app_id") != self._app_id
                or header.get("event_type") != "im.message.receive_v1"
                or sender.get("sender_type") != "user"
                or message.get("chat_type") != "p2p"
                or message.get("message_type") != "text"
            ):
                raise FeishuRejected()
            content = _object(json.loads(_string(message.get("content"))))
            text = content.get("text")
            if not isinstance(text, str):
                raise FeishuRejected()
            return FeishuEvent(
                self._app_id,
                _string(header.get("event_id")),
                _string(sender_id.get("open_id")),
                _string(message.get("chat_id")),
                _string(message.get("message_id")),
                text,
            )
        except (ValueError, TypeError, UnicodeError, binascii.Error):
            raise FeishuRejected() from None
