"""Renew the tenant credential before updating the same development card."""

import json
from time import monotonic
from urllib.parse import quote
from uuid import NAMESPACE_URL, uuid5

import httpx

from .contracts import Card, DeliveryError, PermanentDeliveryError


class Feishu:
    def __init__(self, client: httpx.Client, chat_id: str):
        self.client = client
        self.chat_id = chat_id

    def send(self, key: str, message_id: str | None, card: Card) -> str:
        try:
            return self._send(key, message_id, card)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if 400 <= status < 500 and status not in (401, 408, 409, 425, 429):
                raise PermanentDeliveryError("receiver rejected delivery") from None
            raise DeliveryError("notification transport unavailable") from None
        except httpx.HTTPError:
            raise DeliveryError("notification transport unavailable") from None

    def _send(self, key: str, message_id: str | None, card: Card) -> str:
        elements: list[object] = [
            {"tag": "div", "text": {"tag": "plain_text", "content": card.text}}
        ]
        if card.url:
            elements.append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "查看完整报告"},
                            "url": card.url,
                        }
                    ],
                }
            )
        content = json.dumps(
            {
                "config": {"update_multi": True},
                "header": {
                    "template": "green" if card.title.startswith("已恢复") else "orange",
                    "title": {"tag": "plain_text", "content": card.title},
                },
                "elements": elements,
            },
            ensure_ascii=False,
        )
        path = "/open-apis/im/v1/messages"
        if message_id:
            response = self.client.patch(
                f"{path}/{quote(message_id, safe='')}", json={"content": content}
            )
        else:
            response = self.client.post(
                path,
                params={"receive_id_type": "chat_id"},
                json={
                    "receive_id": self.chat_id,
                    "msg_type": "interactive",
                    "content": content,
                    "uuid": str(uuid5(NAMESPACE_URL, key)),
                },
            )
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError:
            raise DeliveryError("invalid response") from None
        if not isinstance(data, dict) or data.get("code") != 0:
            raise DeliveryError("unacknowledged card")
        if message_id:
            return message_id
        payload = data.get("data")
        sent = payload.get("message_id") if isinstance(payload, dict) else None
        if not isinstance(sent, str) or not sent:
            raise DeliveryError("missing message id")
        return sent


class DevelopmentBot(Feishu):
    expires_at = 0.0

    def authorize(self, app_id: str, secret: str) -> None:
        self._credentials = {"app_id": app_id, "app_secret": secret}
        self._refresh()

    def _refresh(self) -> None:
        self.client.headers.pop("Authorization", None)
        response = self.client.post(
            "/open-apis/auth/v3/tenant_access_token/internal", json=self._credentials
        )
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError:
            raise DeliveryError("Invalid Feishu authorization response") from None
        if not isinstance(data, dict) or data.get("code") != 0:
            raise DeliveryError("Feishu authorization failed")
        token, ttl = data.get("tenant_access_token"), data.get("expire")
        if not isinstance(token, str) or not token or not isinstance(ttl, int) or ttl <= 0:
            raise DeliveryError("Invalid Feishu credential")
        self.client.headers["Authorization"] = f"Bearer {token}"
        self.expires_at = monotonic() + ttl - 60

    def send(self, key: str, message_id: str | None, card: Card) -> str:
        try:
            if monotonic() >= self.expires_at:
                self._refresh()
            return super().send(key, message_id, card)
        except httpx.HTTPError:
            self.expires_at = 0
            raise DeliveryError("credential refresh unavailable") from None
        except DeliveryError:
            self.expires_at = 0
            raise
