import http.client
import json
from collections.abc import Callable
from contextlib import closing

from agent_foundry.framework.authorization import CallContext

from .receiver import FeishuEvent


class FeishuSendError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("feishu_send_failed")


def failure_notice(context: CallContext) -> str:
    return f"请求未能完成，请稍后重试。参考编号：{context.request_id}"


class FeishuSender:
    """仅接收来源已认证的单聊事件。调用方确认交付权限后传入最终正文。"""

    def __init__(self, *, app_id: str, tenant_access_token: Callable[[], str]) -> None:
        if not CallContext.valid_identity_field(app_id):
            raise ValueError("feishu_app_id_required")
        self._app_id = app_id
        self._token = tenant_access_token

    def send_final(self, event: FeishuEvent, text: str) -> str:
        if event.app_id != self._app_id:
            raise FeishuSendError()
        return self.send_text(event.chat_id, text)

    def send_text(self, chat_id: str, text: str) -> str:
        """仅由已核对原始单聊目标的连接调用。"""
        if not CallContext.valid_identity_field(chat_id):
            raise FeishuSendError()
        try:
            return self._send(chat_id, text)
        except Exception:
            # 退出异常处理后再抛出，避免异常链保留请求头、正文或凭据提供方的错误。
            error = FeishuSendError()
        raise error

    def _send(self, chat_id: str, text: str) -> str:
        token = self._token()
        if not token:
            raise FeishuSendError()
        body = json.dumps(
            {
                "receive_id": chat_id,
                "msg_type": "text",
                "content": json.dumps({"text": text}, ensure_ascii=False, separators=(",", ":")),
            },
            ensure_ascii=False,
        ).encode()
        with closing(http.client.HTTPSConnection("open.feishu.cn", timeout=10)) as connection:
            connection.request(
                "POST",
                "/open-apis/im/v1/messages?receive_id_type=chat_id",
                body,
                {
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
            )
            response = connection.getresponse()
            if response.status != 200:
                raise FeishuSendError()
            payload = json.loads(response.read())
        if (
            not isinstance(payload, dict)
            or type(payload.get("code")) is not int
            or payload["code"] != 0
        ):
            raise FeishuSendError()
        data = payload.get("data")
        message_id = data.get("message_id") if isinstance(data, dict) else None
        if not isinstance(message_id, str) or not message_id.strip():
            raise FeishuSendError()
        return message_id

    def send_failure(self, event: FeishuEvent, context: CallContext) -> str:
        return self.send_final(event, failure_notice(context))
