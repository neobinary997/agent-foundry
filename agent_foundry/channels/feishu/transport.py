import http.client
import json
from collections.abc import Callable, Mapping
from contextlib import closing
from threading import Lock
from typing import Protocol
from uuid import uuid4

from agent_foundry.channels.adapters import (
    AuthenticatedMessage,
    ChannelFailure,
    ChannelStatus,
    ChannelUpdate,
    TransportConnection,
)
from agent_foundry.channels.identity import DenialReason

from . import sdk
from .adapter import FEISHU
from .receiver import FeishuRejected, _object, _parse_event
from .sdk import RejectedFrame, SdkSocket
from .sender import FeishuSender, FeishuSendError


def _tenant_token(app_id: str, secret: str) -> str:
    with closing(http.client.HTTPSConnection("open.feishu.cn", timeout=10)) as connection:
        connection.request(
            "POST",
            "/open-apis/auth/v3/tenant_access_token/internal",
            json.dumps({"app_id": app_id, "app_secret": secret}).encode(),
            {"Content-Type": "application/json; charset=utf-8"},
        )
        response = connection.getresponse()
        data = json.loads(response.read())
    if response.status not in (200, 401, 403):
        raise ConnectionError("feishu_connection_failed")
    token = data.get("tenant_access_token")
    if (
        response.status != 200
        or type(data.get("code")) is not int
        or data["code"] != 0
        or not isinstance(token, str)
        or not token.strip()
    ):
        raise PermissionError("feishu_authentication_failed")
    return token


class Socket(Protocol):
    def listen(
        self, receive: Callable[[bytes], None], disconnected: Callable[[], None]
    ) -> None: ...
    def stop(self) -> None: ...


class _Connection:
    def __init__(
        self, socket: Socket, sender: FeishuSender, notify: Callable[[ChannelUpdate], None]
    ) -> None:
        self.socket = socket
        self.sender = sender
        self.notify = notify
        self.active = True
        self._lock = Lock()

    def send_final(self, chat_id: str, text: str) -> str:
        if not self.active:
            raise FeishuSendError()
        return self.sender.send_text(chat_id, text)

    def stop(self) -> None:
        self._close(ChannelUpdate(ChannelStatus.DISABLED))

    def disconnected(self) -> None:
        self._close(ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED))

    def _close(self, update: ChannelUpdate) -> None:
        with self._lock:
            if not self.active:
                return
            self.active = False
        self.socket.stop()
        self.notify(update)


class FeishuTransport:
    def __init__(
        self,
        *,
        record_denial: Callable[[str, str, DenialReason, str], None],
        connect: Callable[[str, str], Socket] | None = None,
    ) -> None:
        self._deny = record_denial
        self._connect = connect if connect is not None else SdkSocket

    def test_connection(self, method: str, fields: Mapping[str, str]) -> None:
        FEISHU.validate(method, fields)
        try:
            _tenant_token(fields["application_id"], fields["app_secret"])
            sdk.probe_endpoint(fields["application_id"], fields["app_secret"])
            return
        except PermissionError:
            self._deny("feishu", uuid4().hex, "unauthenticated", fields["application_id"])
            error: Exception = PermissionError("feishu_authentication_failed")
        except Exception:
            error = ConnectionError("feishu_connection_failed")
        raise error

    def start(
        self,
        method: str,
        fields: Mapping[str, str],
        receive: Callable[[AuthenticatedMessage], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> TransportConnection:
        FEISHU.validate(method, fields)
        app_id, secret = fields["application_id"], fields["app_secret"]
        notify(ChannelUpdate(ChannelStatus.CONNECTING))
        try:
            socket = self._connect(app_id, secret)
        except PermissionError:
            notify(ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.AUTHENTICATION))
            self._deny("feishu", uuid4().hex, "unauthenticated", app_id)
            error: Exception = PermissionError("feishu_authentication_failed")
        except Exception:
            notify(ChannelUpdate(ChannelStatus.FAILED, ChannelFailure.DISCONNECTED))
            error = ConnectionError("feishu_connection_failed")
        else:
            return self._listen(socket, app_id, secret, receive, notify)
        raise error

    def _listen(
        self,
        socket: Socket,
        app_id: str,
        secret: str,
        receive: Callable[[AuthenticatedMessage], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> TransportConnection:
        sender = FeishuSender(
            app_id=app_id, tenant_access_token=lambda: _tenant_token(app_id, secret)
        )
        connection = _Connection(socket, sender, notify)

        def deliver(body: bytes) -> None:
            if not connection.active:
                self._deny("feishu", uuid4().hex, "unauthenticated", app_id)
                return
            try:
                event = _parse_event(app_id, _object(json.loads(body)))
            except (ValueError, TypeError, FeishuRejected):
                event = None
            if event is None:
                self._deny("feishu", uuid4().hex, "unauthenticated", app_id)
                raise RejectedFrame("feishu_event_rejected")
            receive(
                AuthenticatedMessage(
                    app_id,
                    event.sender_open_id,
                    event.chat_id,
                    event.event_id,
                    event.message_id,
                    event.text,
                )
            )

        try:
            notify(ChannelUpdate(ChannelStatus.CONNECTED))
            socket.listen(deliver, connection.disconnected)
            return connection
        except Exception:
            connection.disconnected()
        raise ConnectionError("feishu_connection_failed")
