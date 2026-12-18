from typing import Protocol

from opspilot.runtime.state import Value


class Card(Value):
    title: str
    text: str
    url: str | None


class Transport(Protocol):
    def send(self, key: str, message_id: str | None, card: Card) -> str: ...


class DeliveryError(Exception):
    """Unacknowledged send or update, safe to retry with the same key."""


class PermanentDeliveryError(DeliveryError):
    """An operator must repair the receiver or payload before redelivery."""
