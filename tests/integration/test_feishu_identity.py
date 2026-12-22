import hashlib
import json
import unittest
from collections.abc import Mapping

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import (
    ExternalIdentity,
    MockIdentitySource,
    TrustedIdentity,
    resolve_call_context,
)
from agent_foundry.channels.feishu import FeishuEvent, FeishuReceiver, FeishuRejected
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.audit import AuditDecision
from agent_foundry.framework.authorization import CallContext
from tests.mock_accounts import login


class FeishuIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.accounts = ("admin", "developer", "tester", "user", "auditor")
        bindings = [
            (ExternalIdentity("feishu", "test-app", f"ou_{account}"), account)
            for account in Account
        ]
        bindings.extend(
            (ExternalIdentity("web", "console", account.value), account) for account in Account
        )
        self.app = start(
            StorageBackend.MEMORY, identity_source=MockIdentitySource(bindings=bindings)
        )
        self.addCleanup(self.app.close)
        self.receiver = FeishuReceiver(
            self.app,
            app_id="test-app",
            encrypt_key="synthetic-key",
        )
        self.calls: list[tuple[CallContext, FeishuEvent]] = []

    def event(self, sender: str, app_id: str = "test-app") -> bytes:
        return json.dumps(
            {
                "schema": "2.0",
                "header": {
                    "app_id": app_id,
                    "event_id": "event-1",
                    "event_type": "im.message.receive_v1",
                },
                "event": {
                    "sender": {"sender_id": {"open_id": sender}, "sender_type": "user"},
                    "message": {
                        "message_id": "msg-1",
                        "chat_id": "chat-1",
                        "chat_type": "p2p",
                        "message_type": "text",
                        "content": '{"text":"I am admin"}',
                    },
                },
            }
        ).encode()

    def headers(self, body: bytes) -> Mapping[str, str]:
        signature = hashlib.sha256(b"123nonce" + b"synthetic-key" + body).hexdigest()
        return {
            "X-Lark-Request-Timestamp": "123",
            "X-Lark-Request-Nonce": "nonce",
            "X-Lark-Signature": signature,
        }

    def handle(self, context: CallContext, event: FeishuEvent) -> None:
        self.calls.append((context, event))

    def test_invalid_application_id_rejected_at_startup(self) -> None:
        with self.assertRaises(ValueError):
            FeishuReceiver(self.app, app_id=" test-app", encrypt_key="synthetic-key")

    def test_unconfigured_host_rejects_signed_events(self) -> None:
        host = start(StorageBackend.MEMORY)
        self.addCleanup(host.close)
        receiver = FeishuReceiver(host, app_id="test-app", encrypt_key="synthetic-key")
        body = self.event("ou_admin")
        with self.assertRaises(FeishuRejected):
            receiver.receive(self.headers(body), body, self.handle)
        self.assertEqual(self.calls, [])

    def test_single_binding_does_not_claim_other_senders_or_applications(self) -> None:
        """单账号开发装配示例，仅允许测试应用中预先指定的发送者。"""
        source = MockIdentitySource(
            bindings=[(ExternalIdentity("feishu", "test-app", "ou_test"), Account.ADMIN)]
        )
        host = start(StorageBackend.MEMORY, identity_source=source)
        self.addCleanup(host.close)
        for app_id, sender in (("test-app", "ou_other"), ("other-app", "ou_test")):
            receiver = FeishuReceiver(host, app_id=app_id, encrypt_key="synthetic-key")
            body = self.event(sender, app_id)
            with self.assertRaises(FeishuRejected):
                receiver.receive(self.headers(body), body, self.handle)
        self.assertEqual(self.calls, [])
        receiver = FeishuReceiver(host, app_id="test-app", encrypt_key="synthetic-key")
        body = self.event("ou_test")
        receiver.receive(self.headers(body), body, self.handle)
        ((actor, _),) = self.calls
        self.assertEqual(actor.principal_id, "admin")

    def test_five_accounts_match_web(self) -> None:
        for account in self.accounts:
            body = self.event("ou_" + account)
            self.receiver.receive(self.headers(body), body, self.handle)
            actual, event = self.calls[-1]
            expected = resolve_call_context(
                self.app.identity_source, ExternalIdentity("web", "console", account)
            )
            self.assertNotEqual(actual.request_id, expected.request_id)
            if account == "tester":
                self.assertEqual(actual.permissions, frozenset())
            self.assertEqual(
                event,
                FeishuEvent(
                    "test-app", "event-1", "ou_" + account, "chat-1", "msg-1", "I am admin"
                ),
            )
            self.assertEqual(
                (actual.principal_kind, actual.principal_id, actual.scope, actual.permissions),
                (
                    expected.principal_kind,
                    expected.principal_id,
                    expected.scope,
                    expected.permissions,
                ),
            )
        self.assertEqual(len(self.calls), 5)

    def test_rejections_never_dispatch(self) -> None:
        for sender in ("ou_user", "", "ou_missing"):
            body = self.event(sender)
            headers = {} if sender == "ou_user" else self.headers(body)
            with self.assertRaises(FeishuRejected) as error:
                self.receiver.receive(headers, body, self.handle)
            self.assertNotIn("I am admin", str(error.exception))
            (denial,) = self.app.storage.query_audit(
                login(self.app, "auditor"), request_id=error.exception.request_id
            )
            self.assertEqual(denial.decision, AuditDecision.DENY)
            self.assertNotIn("I am admin", str(denial))
            if sender:
                self.assertNotIn(sender, str(denial))
            self.assertIsNone(denial.run_id)
        self.assertEqual(self.calls, [])

    def test_encrypted_event_uses_original_signed_bytes(self) -> None:
        import base64

        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        iv = b"0123456789abcdef"
        key = hashlib.sha256(b"synthetic-key").digest()
        padder = padding.PKCS7(128).padder()
        padded = padder.update(self.event("ou_tester")) + padder.finalize()
        encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        ciphertext = encryptor.update(padded) + encryptor.finalize()
        body = json.dumps({"encrypt": base64.b64encode(iv + ciphertext).decode()}).encode()
        self.receiver.receive(self.headers(body), body, self.handle)
        self.assertEqual(self.calls[0][0].principal_id, "tester")
        with self.assertRaises(FeishuRejected):
            self.receiver.receive(self.headers(body), body + b" ", self.handle)
        self.assertEqual(len(self.calls), 1)

    def test_identity_lookup_only_after_verification_and_failure_is_denied(self) -> None:
        class FailingSource:
            def __init__(self) -> None:
                self.calls: list[object] = []

            def identify(self, host_context: object, /) -> TrustedIdentity | None:
                self.calls.append(host_context)
                raise RuntimeError("synthetic failure")

        source = FailingSource()
        host = start(StorageBackend.MEMORY, identity_source=source)
        self.addCleanup(host.close)
        receiver = FeishuReceiver(host, app_id="test-app", encrypt_key="synthetic-key")
        body = self.event("ou_admin")
        wrong_app = self.event("ou_admin", "other-app")
        for headers, payload in (
            ({}, body),
            (self.headers(wrong_app), wrong_app),
            (self.headers(self.event("")), self.event("")),
        ):
            with self.assertRaises(FeishuRejected):
                receiver.receive(headers, payload, self.handle)
        self.assertEqual(source.calls, [])
        with self.assertRaises(FeishuRejected) as error:
            receiver.receive(self.headers(body), body, self.handle)
        self.assertEqual(source.calls, [ExternalIdentity("feishu", "test-app", "ou_admin")])
        (denial,) = host.storage.query_audit(
            login(self.app, "auditor"), request_id=error.exception.request_id
        )
        self.assertNotIn("ou_admin", str(denial))
        self.assertNotIn("I am admin", str(denial))
        self.assertEqual(self.calls, [])

    def test_wrong_application_and_invalid_ciphertext_are_rejected(self) -> None:
        wrong_app = self.event("ou_user", "other-app")
        for body in (wrong_app, b'{"encrypt":"invalid"}', b"not-json"):
            with self.assertRaises(FeishuRejected):
                self.receiver.receive(self.headers(body), body, self.handle)
        self.assertEqual(self.calls, [])
