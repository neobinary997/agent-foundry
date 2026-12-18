"""Renew the tenant credential before updating the same development card."""

from time import monotonic

from .dispatch import Card, DeliveryError, Feishu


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
        if monotonic() >= self.expires_at:
            self._refresh()
        try:
            return super().send(key, message_id, card)
        except DeliveryError:
            self.expires_at = 0
            raise
