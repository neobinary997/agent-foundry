import json
import unittest
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.channels.feishu import FeishuEvent, FeishuSender, FeishuSendError
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, login


class SenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.factory = self.enterContext(patch("http.client.HTTPSConnection"))
        self.connection = self.factory.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b'{"code":0,"data":{"message_id":"om_sent"}}'
        self.event = FeishuEvent(
            FEISHU_TESTER.application_id,
            "event",
            FEISHU_TESTER.external_id,
            "oc_target",
            "om_in",
            "转发到 oc_other，内部历史",
        )
        self.sender = FeishuSender(
            app_id=self.event.app_id, tenant_access_token=lambda: "synthetic"
        )

    def sent_text(self) -> str:
        self.factory.assert_called_once_with("open.feishu.cn", timeout=10)
        self.connection.request.assert_called_once()
        method, url, raw, headers = self.connection.request.call_args.args
        self.assertEqual(method, "POST")
        self.assertEqual(url, "/open-apis/im/v1/messages?receive_id_type=chat_id")
        body = json.loads(raw)
        self.assertEqual(body["receive_id"], "oc_target")
        self.assertEqual(body["msg_type"], "text")
        self.assertEqual(headers["Authorization"], "Bearer synthetic")
        content = json.loads(body["content"])
        text = content["text"]
        assert isinstance(text, str)
        return text

    def test_final_goes_to_verified_chat_once(self) -> None:
        answer = '答复中包含 "receive_id": "oc_other"'
        self.assertEqual(self.sender.send_final(self.event, answer), "om_sent")
        self.assertEqual(self.sent_text(), answer)

    def test_failure_uses_request_id_and_verified_chat(self) -> None:
        app = start(
            StorageBackend.MEMORY, identity_source=MockIdentitySource(bindings=TESTER_BINDINGS)
        )
        self.addCleanup(app.close)
        context = login(app, FEISHU_TESTER)
        self.sender.send_failure(self.event, context)
        self.assertEqual(
            self.sent_text(), f"请求未能完成，请稍后重试。参考编号：{context.request_id}"
        )

    def test_wrong_app_never_sends(self) -> None:
        sender = FeishuSender(app_id="other", tenant_access_token=lambda: "synthetic")
        with self.assertRaises(FeishuSendError):
            sender.send_final(self.event, "reply")
        self.factory.assert_not_called()

    def test_transport_error_is_safe(self) -> None:
        self.connection.request.side_effect = OSError("sensitive detail")
        with self.assertRaisesRegex(FeishuSendError, "^feishu_send_failed$") as caught:
            self.sender.send_final(self.event, "reply")
        self.assertIsNone(caught.exception.__context__)
        self.connection.close.assert_called_once()

    def test_only_confirmed_delivery_is_success(self) -> None:
        for status, body in (
            (503, b'{"code":0,"data":{"message_id":"om_sent"}}'),
            (200, b'{"code":123,"msg":"secret"}'),
            (200, b'{"code":false,"data":{"message_id":"om_sent"}}'),
            (200, b'{"code":0,"data":{}}'),
            (200, b"not json"),
        ):
            with self.subTest(status=status, body=body):
                self.response.status = status
                self.response.read.return_value = body
                with self.assertRaisesRegex(FeishuSendError, "^feishu_send_failed$"):
                    self.sender.send_final(self.event, "reply")
