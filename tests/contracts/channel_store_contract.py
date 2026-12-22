import unittest
from dataclasses import replace
from uuid import uuid4

from agent_foundry.channels import MockIdentitySource, resolve_call_context
from agent_foundry.framework.interfaces.channels import ChannelInstance, ChannelStore


class ChannelStoreContract(unittest.TestCase):
    """后端在同一测试事务中提供 ChannelStore。"""

    def create_store(self) -> ChannelStore:
        raise NotImplementedError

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
        store.insert_instance(first)
        other = replace(first, instance_id=uuid4().hex, scope="another-scope")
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
        store.insert_instance(instance)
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
            store.insert_instance(instance)
            keys.append((admin.scope, instance.instance_id, "same-user"))
        x, y = keys
        store.change_mapping(*x, expected=None, account="tester")
        self.assertIsNone(store.get_mapping(*y))
        with self.assertRaises(ValueError):
            store.change_mapping(*x, expected=None, account="user")
        self.assertEqual(store.list_mappings(admin.scope, x[1]), (("same-user", "tester"),))
        store.change_mapping(*x, expected="tester", account=None)
        self.assertIsNone(store.get_mapping(*x))
