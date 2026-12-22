import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from threading import Lock
from typing import Protocol
from uuid import uuid4

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from agent_foundry.channels.identity import (
    ChannelHost,
    DenialReason,
    ExternalIdentity,
    IdentityRejected,
    resolve_call_context,
)
from agent_foundry.framework.authorization import CallContext

_CHANNEL = "feishu"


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


class FeishuEventDeduplicator:
    """仅在来源认证和身份映射后调用。进程内同一应用的每个事件只派发一次。

    下游可能已提交执行或发出回复，首投抛错也不再次派发。
    """

    def __init__(self) -> None:
        self._dispatched: set[tuple[str, str]] = set()
        self._lock = Lock()

    def claim(self, app_id: str, event_id: str) -> bool:
        key = (app_id, event_id)
        with self._lock:
            if key in self._dispatched:
                return False
            self._dispatched.add(key)
            return True

    def dispatch[Result](
        self,
        context: CallContext,
        event: FeishuEvent,
        handle: Callable[[CallContext, FeishuEvent], Result],
    ) -> Result | None:
        if not self.claim(event.app_id, event.event_id):
            return None
        return handle(context, event)


class FeishuHost(ChannelHost, Protocol):
    @property
    def feishu_events(self) -> FeishuEventDeduplicator: ...

    def record_adapter_denial(
        self, channel: str, request_id: str, reason: DenialReason, application_id: str
    ) -> None: ...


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
        self,
        host: FeishuHost,
        *,
        app_id: str,
        encrypt_key: str,
        deduplicator: FeishuEventDeduplicator | None = None,
    ) -> None:
        if not CallContext.valid_identity_field(app_id) or not encrypt_key:
            raise ValueError("feishu_app_id_and_encrypt_key_required")
        self._app_id = app_id
        self._encrypt_key = encrypt_key
        self._host = host
        self._deduplicator = deduplicator if deduplicator is not None else host.feishu_events

    def receive[Result](
        self,
        headers: Mapping[str, str],
        body: bytes,
        handle: Callable[[CallContext, FeishuEvent], Result],
    ) -> Result:
        try:
            verified = self._verify(headers, body)
            identity = ExternalIdentity(_CHANNEL, verified.app_id, verified.sender_open_id)
            context = resolve_call_context(self._host.identity_source, identity)
        except (FeishuRejected, IdentityRejected) as error:
            self._host.record_adapter_denial(
                _CHANNEL, error.request_id, "unauthenticated", self._app_id
            )
            raise FeishuRejected(error.request_id) from None
        return handle(context, verified)

    def receive_once[Result](
        self,
        headers: Mapping[str, str],
        body: bytes,
        handle: Callable[[CallContext, FeishuEvent], Result],
    ) -> Result | None:
        """验签和身份映射后交付首次事件，重投返回 None。"""

        def dispatch(context: CallContext, event: FeishuEvent) -> Result | None:
            return self._deduplicator.dispatch(context, event, handle)

        return self.receive(headers, body, dispatch)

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
            return _parse_event(self._app_id, payload)
        except (ValueError, TypeError, UnicodeError, binascii.Error):
            raise FeishuRejected() from None


def _parse_event(app_id: str, payload: dict[str, object]) -> FeishuEvent:
    header = _object(payload.get("header"))
    event = _object(payload.get("event"))
    sender = _object(event.get("sender"))
    sender_id = _object(sender.get("sender_id"))
    message = _object(event.get("message"))
    if (
        payload.get("schema") != "2.0"
        or header.get("app_id") != app_id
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
        app_id,
        _string(header.get("event_id")),
        _string(sender_id.get("open_id")),
        _string(message.get("chat_id")),
        _string(message.get("message_id")),
        text,
    )
