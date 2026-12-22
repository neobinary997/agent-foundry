import unittest
from dataclasses import replace
from uuid import uuid4

from agent_foundry.channels import MockIdentitySource, resolve_call_context
from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditResult
from agent_foundry.framework.interfaces.channels import ChannelInstance, ChannelStore
from agent_foundry.framework.interfaces.storage import Storage


class ChannelStoreContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.addCleanup(self.storage.close)

    def create_store(self) -> ChannelStore:
        return self.enterContext(self.storage.transaction()).channels

    def test_application_is_unique_across_scopes_and_stable_across_edits(self) -> None:
        store = self.create_store()
        admin = resolve_call_context(MockIdentitySource(), "admin")
        first = ChannelInstance.create(
            admin,
            name="X",
            channel="feishu",
            application_id="app",
            method="websocket",
            credential_ref=uuid4(),
        )
        store.save_credential(first.credential_ref, b"encrypted")
        store.insert_instance(first)
        other = replace(
            first, instance_id=uuid4().hex, scope="another-scope", credential_ref=uuid4()
        )
        store.save_credential(other.credential_ref, b"other")
        with self.assertRaises(ValueError):
            store.insert_instance(other)
        self.assertIsNone(store.get_instance(other.scope, first.instance_id))
        store.insert_instance(replace(other, channel="custom_im"))
        self.assertEqual(store.find_application("feishu", "app"), first)
        edited = replace(first, name="Y", revision=2)
        for invalid in (
            replace(edited, application_id="new"),
            replace(edited, channel="other"),
            first,
        ):
            with self.assertRaises(ValueError):
                store.update_instance(invalid)
        store.update_instance(edited)
        self.assertEqual(store.list_instances(admin.scope), (edited,))

    def test_unbound_instance_cannot_be_enabled(self) -> None:
        store = self.create_store()
        admin = resolve_call_context(MockIdentitySource(), "admin")
        instance = ChannelInstance.create(
            admin,
            name="X",
            channel="feishu",
            application_id="app",
            method="websocket",
            credential_ref=uuid4(),
        )
        store.save_credential(instance.credential_ref, b"ciphertext")
        store.insert_instance(instance)
        with self.assertRaises(ValueError):
            store.delete_credential(instance.credential_ref)
        with self.assertRaises(LookupError):
            store.update_instance(replace(instance, enabled=True, revision=2))
        self.assertEqual(store.get_instance(admin.scope, instance.instance_id), instance)

    def test_same_external_id_does_not_share_an_employee_across_instances(self) -> None:
        store = self.create_store()
        admin = resolve_call_context(MockIdentitySource(), "admin")
        keys = []
        for app_id in ("X", "Y"):
            instance = ChannelInstance.create(
                admin,
                name=app_id,
                channel="feishu",
                application_id=app_id,
                method="websocket",
                credential_ref=uuid4(),
            )
            store.save_credential(instance.credential_ref, b"ciphertext")
            store.insert_instance(instance)
            keys.append((admin.scope, instance.instance_id, "same-user"))
        x, y = keys
        store.change_mapping(*x, expected=None, account="tester")
        self.assertIsNone(store.get_mapping(*y))
        with self.assertRaises(LookupError):
            store.change_mapping("other", x[1], "same-user", expected="tester", account="user")
        with self.assertRaises(ValueError):
            store.change_mapping(*x, expected=None, account="user")
        self.assertEqual(store.list_mappings(admin.scope, x[1]), (("same-user", "tester"),))
        store.change_mapping(*x, expected="tester", account=None)
        self.assertIsNone(store.get_mapping(*x))

    def test_credential_reference_cannot_be_overwritten(self) -> None:
        store = self.create_store()
        ref = uuid4()
        store.save_credential(ref, b"synthetic-ciphertext")
        with self.assertRaises(ValueError):
            store.save_credential(ref, b"changed")
        self.assertEqual(store.get_credential(ref), b"synthetic-ciphertext")
        store.delete_credential(ref)
        self.assertIsNone(store.get_credential(ref))

    def test_audit_failure_rolls_back_configuration_credentials_and_mapping(self) -> None:
        admin = resolve_call_context(MockIdentitySource(), "admin")
        original = ChannelInstance("bot", admin.scope, "X", "feishu", "app", "websocket", uuid4())
        key = (admin.scope, "bot", "sender")
        event = AuditEvent(admin, AuditAction.CHANNEL_CREATE, "bot", result=AuditResult.SUCCESS)
        with self.storage.transaction() as tx:
            tx.channels.save_credential(original.credential_ref, b"old")
            tx.channels.insert_instance(original)
            tx.channels.change_mapping(*key, expected=None, account="tester")
            tx.audit.append(event)

        new_ref = uuid4()
        with self.assertRaisesRegex(ValueError, "审计 ID 重复"), self.storage.transaction() as tx:
            tx.channels.save_credential(new_ref, b"new")
            tx.channels.update_instance(replace(original, revision=2, credential_ref=new_ref))
            tx.channels.delete_credential(original.credential_ref)
            tx.channels.change_mapping(*key, expected="tester", account="user")
            tx.audit.append(event)

        with self.storage.transaction() as tx:
            self.assertEqual(tx.channels.get_instance(admin.scope, "bot"), original)
            self.assertEqual(tx.channels.get_credential(original.credential_ref), b"old")
            self.assertIsNone(tx.channels.get_credential(new_ref))
            self.assertEqual(tx.channels.get_mapping(*key), "tester")
