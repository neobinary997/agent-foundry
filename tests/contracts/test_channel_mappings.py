import unittest

from agent_foundry.channels import MockIdentitySource, resolve_call_context
from agent_foundry.channels.identity import ExternalIdentity, IdentityRejected
from agent_foundry.channels.mock_identity import Account


class DynamicIdentityTests(unittest.TestCase):
    def test_registered_application_never_falls_back_to_static_binding(self) -> None:
        external = ExternalIdentity("feishu", "app", "sender")
        source = MockIdentitySource(bindings=((external, Account.TESTER),))
        state: list[str | None] = ["user"]
        bound = source.with_mappings(lambda identity: ("development", state[0]))
        self.assertEqual(resolve_call_context(bound, external).principal_id, "user")
        state[0] = None
        self.assertIsNone(bound.identify(external))
        self.assertEqual(resolve_call_context(source, external).principal_id, "tester")

    def test_unknown_application_preserves_explicit_static_binding(self) -> None:
        external = ExternalIdentity("web", "console", "tester")
        source = MockIdentitySource(bindings=((external, Account.TESTER),))
        bound = source.with_mappings(lambda identity: None)
        self.assertEqual(resolve_call_context(bound, external).principal_id, "tester")
        self.assertEqual(resolve_call_context(bound, "tester").principal_id, "tester")

    def test_failed_lookup_and_wrong_scope_are_rejected(self) -> None:
        external = ExternalIdentity("feishu", "app", "sender")
        source = MockIdentitySource(bindings=((external, Account.TESTER),))

        def unavailable(identity: ExternalIdentity) -> tuple[str, str | None] | None:
            raise OSError("unavailable")

        with self.assertRaises(IdentityRejected):
            resolve_call_context(source.with_mappings(unavailable), external)
        with self.assertRaises(IdentityRejected):
            resolve_call_context(
                source.with_mappings(lambda identity: ("other", "admin")), external
            )
