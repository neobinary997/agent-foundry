import json
import unittest
from dataclasses import FrozenInstanceError

from agent_foundry.channels import (
    ExternalIdentity,
    IdentityRejected,
    MockIdentitySource,
    TrustedIdentity,
    dispatch,
)
from agent_foundry.channels.mock_identity import Account
from agent_foundry.framework.authorization import CallContext, PrincipalKind


class UnavailableHost:
    def identify(self, host_context: str) -> TrustedIdentity | None:
        raise OSError("identity source unavailable")


def application(context: CallContext, _message: dict[str, object]) -> CallContext:
    return context


def reject_if_called(_context: CallContext, _message: dict[str, object]) -> None:
    raise AssertionError("身份未通过验证的请求进入了应用")


class IdentityTests(unittest.TestCase):
    def test_external_identity_requires_complete_fields_and_an_audit_safe_channel(self) -> None:
        sender = ExternalIdentity("custom_im", "app", "sender")
        with self.assertRaises(FrozenInstanceError):
            type(sender).__setattr__(sender, "external_id", "admin")
        for fields in (
            ("", "app", "sender"),
            ("custom im", "app", "sender"),
            ("custom/im", "app", "sender"),
            ("web", "", "sender"),
            ("web", " app", "sender"),
            ("web", "app", " "),
            ("web", "app", "sender "),
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                ExternalIdentity(*fields)

    def test_invalid_or_conflicting_bindings_fail_at_startup(self) -> None:
        sender = ExternalIdentity("custom_im", "app", "sender")
        for bindings in (
            [(sender, Account.TESTER), (sender, Account.ADMIN)],
            [(sender, json.loads('"unknown"'))],
            [(json.loads("null"), Account.ADMIN)],
            json.loads('[["incomplete"]]'),
        ):
            with self.subTest(bindings=bindings), self.assertRaises(ValueError):
                MockIdentitySource(bindings=bindings)
        with self.assertRaises(ValueError):
            MockIdentitySource({}, bindings=[(sender, Account.ADMIN)])

    def test_only_the_complete_bound_identity_reaches_application(self) -> None:
        sender = ExternalIdentity("custom_im", "app", "sender")
        source = MockIdentitySource(bindings=[(sender, Account.TESTER)])
        message: dict[str, object] = {"external_id": "sender", "principal_id": "admin"}
        self.assertEqual(dispatch(source, sender, message, application).principal_id, "tester")
        for identities, host in (
            (source, ExternalIdentity("other", "app", "sender")),
            (source, ExternalIdentity("custom_im", "other", "sender")),
            (source, ExternalIdentity("custom_im", "app", "admin")),
            (source, {"channel": "custom_im", "application_id": "app"}),
            (MockIdentitySource(), sender),
            (MockIdentitySource({}), "admin"),
            (MockIdentitySource({}), sender),
        ):
            with self.subTest(host=host), self.assertRaises(IdentityRejected) as failure:
                dispatch(identities, host, message, reject_if_called)
            self.assertEqual(failure.exception.reason, "unauthenticated")

    def test_unauthenticated_requests_cannot_reach_application(self) -> None:
        source = MockIdentitySource({})
        message: dict[str, object] = {"principal_id": "admin", "request_id": "supplied"}
        rejections = []
        for _ in range(2):
            with self.assertRaises(IdentityRejected) as failure:
                dispatch(source, "unknown", message, reject_if_called)
            self.assertEqual(failure.exception.reason, "unauthenticated")
            self.assertNotEqual(failure.exception.request_id, "supplied")
            rejections.append(failure.exception.request_id)
        self.assertEqual(len(set(rejections)), 2)

    def test_invalid_host_identity_or_scope_cannot_reach_application(self) -> None:
        source = MockIdentitySource(
            {
                "missing-id": TrustedIdentity(PrincipalKind.USER, " ", "reports"),
                "missing-scope": TrustedIdentity(PrincipalKind.SERVICE, "worker", ""),
                "bad-scope": TrustedIdentity(PrincipalKind.USER, "alice", " reports "),
                "bad-permission": TrustedIdentity(
                    PrincipalKind.USER, "alice", "reports", frozenset({" "})
                ),
            }
        )
        message: dict[str, object] = {"principal_id": "admin", "scope": "reports"}
        for host_context, reason in (
            ("missing-id", "invalid_principal"),
            ("missing-scope", "invalid_scope"),
            ("bad-scope", "invalid_scope"),
            ("bad-permission", "invalid_permissions"),
        ):
            with self.subTest(host_context=host_context):
                with self.assertRaises(IdentityRejected) as failure:
                    dispatch(source, host_context, message, reject_if_called)
                self.assertEqual(failure.exception.reason, reason)
                self.assertTrue(failure.exception.request_id)

    def test_source_failure_rejects_with_a_request_id(self) -> None:
        with self.assertRaises(IdentityRejected) as failure:
            dispatch(UnavailableHost(), "user", {}, reject_if_called)
        self.assertEqual(failure.exception.reason, "identity_source_failure")
        self.assertTrue(failure.exception.request_id)
        self.assertIsInstance(failure.exception.__cause__, OSError)

    def test_subject_and_scope_distinguish_grants_despite_spoofed_message(self) -> None:
        source = MockIdentitySource(
            {
                "reports-user": TrustedIdentity(
                    PrincipalKind.USER, "same-id", "reports", frozenset({"audit.read"})
                ),
                "reports-service": TrustedIdentity(PrincipalKind.SERVICE, "same-id", "reports"),
                "sales-user": TrustedIdentity(PrincipalKind.USER, "same-id", "sales"),
            }
        )
        message: dict[str, object] = {
            "principal_kind": "user",
            "principal_id": "admin",
            "scope": "reports",
            "permissions": ["audit.read"],
            "request_id": "supplied",
        }
        user = dispatch(source, "reports-user", message, application)
        service = dispatch(source, "reports-service", message, application)
        other_scope = dispatch(source, "sales-user", message, application)
        retry = dispatch(source, "reports-user", message, application)
        with self.assertRaises(IdentityRejected):
            dispatch(source, "unknown", message, reject_if_called)

        self.assertEqual(
            (user.principal_kind, user.principal_id, user.scope, user.permissions),
            (PrincipalKind.USER, "same-id", "reports", frozenset({"audit.read"})),
        )
        self.assertEqual(
            (service.principal_kind, service.principal_id, service.scope, service.permissions),
            (PrincipalKind.SERVICE, "same-id", "reports", frozenset()),
        )
        self.assertEqual(
            (
                other_scope.principal_kind,
                other_scope.principal_id,
                other_scope.scope,
                other_scope.permissions,
            ),
            (PrincipalKind.USER, "same-id", "sales", frozenset()),
        )
        request_ids = {
            user.request_id,
            service.request_id,
            other_scope.request_id,
            retry.request_id,
        }
        self.assertEqual(len(request_ids), 4)
        self.assertNotIn("supplied", request_ids)
        with self.assertRaises(FrozenInstanceError):
            type(user).__setattr__(user, "scope", "sales")
