import unittest
from uuid import uuid4

from agent_foundry.channels import MockIdentitySource, resolve_call_context
from agent_foundry.channels.identity import ExternalIdentity
from agent_foundry.framework.audit import AuditAction, AuditDecision
from agent_foundry.framework.channel_mappings import ChannelMappings
from agent_foundry.framework.interfaces.channels import ChannelInstance
from agent_foundry.framework.interfaces.storage import Storage


class MappingServiceContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.addCleanup(self.storage.close)
        self.source = MockIdentitySource()
        self.admin = resolve_call_context(self.source, "admin")
        self.instance = ChannelInstance.create(
            self.admin,
            name="test",
            channel="feishu",
            application_id="app",
            method="websocket",
            credential_ref=uuid4(),
        )
        with self.storage.transaction() as tx:
            tx.channels.save_credential(self.instance.credential_ref, b"sample")
            tx.channels.insert_instance(self.instance)
        self.mappings = ChannelMappings(self.storage, self.source.employee_exists)

    def test_explicit_change_and_unbind(self) -> None:
        instance_id = self.instance.instance_id
        self.mappings.bind(self.admin, instance_id, "sender", "tester")
        with self.assertRaises(ValueError):
            self.mappings.bind(self.admin, instance_id, "sender", "user")
        with self.assertRaises(ValueError):
            self.mappings.change(self.admin, instance_id, "sender", "user", "admin")
        self.mappings.change(self.admin, instance_id, "sender", "tester", "user")
        self.assertEqual(self.mappings.list(self.admin, instance_id), (("sender", "user"),))
        self.mappings.unbind(self.admin, instance_id, "sender")
        self.assertEqual(self.mappings.list(self.admin, instance_id), ())

    def test_rejections_are_audited_without_external_identifier(self) -> None:
        user = resolve_call_context(self.source, "user")
        with self.assertRaises(PermissionError):
            self.mappings.bind(user, self.instance.instance_id, "private-sender", "admin")
        with self.assertRaises(ValueError):
            self.mappings.bind(self.admin, self.instance.instance_id, "private-sender", "unknown")
        with self.assertRaises(LookupError):
            self.mappings.bind(self.admin, uuid4().hex, "private-sender", "admin")
        events = self.storage.query_audit(self.admin, request_id=user.request_id)
        self.assertTrue(
            any(
                event.action == AuditAction.MAPPING_BIND and event.decision == AuditDecision.DENY
                for event in events
            )
        )
        self.assertNotIn("private-sender", repr(events))
        self.assertEqual(self.mappings.list(self.admin, self.instance.instance_id), ())

    def test_dynamic_identity_reads_current_mapping(self) -> None:
        def lookup(identity: ExternalIdentity) -> tuple[str, str | None] | None:
            with self.storage.transaction() as tx:
                instance = tx.channels.find_application(identity.channel, identity.application_id)
                if instance is None:
                    return None
                return instance.scope, tx.channels.get_mapping(
                    instance.scope, instance.instance_id, identity.external_id
                )

        source = self.source.with_mappings(lookup)
        identity = ExternalIdentity("feishu", "app", "sender")
        self.assertIsNone(source.identify(identity))
        self.mappings.bind(self.admin, self.instance.instance_id, "sender", "tester")
        self.assertEqual(resolve_call_context(source, identity).principal_id, "tester")
        self.mappings.change(self.admin, self.instance.instance_id, "sender", "tester", "user")
        self.assertEqual(resolve_call_context(source, identity).principal_id, "user")
        self.mappings.unbind(self.admin, self.instance.instance_id, "sender")
        self.assertIsNone(source.identify(identity))
        self.assertIsNone(source.identify(ExternalIdentity("feishu", "other", "sender")))
