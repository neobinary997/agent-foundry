import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.agents import BotBinding
from agent_foundry.framework.interfaces.channels import ChannelInstance
from agent_foundry.storage.memory import MemoryStorage
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import channel_store_contract
from tests.mock_accounts import login


class ChannelInstanceTests(unittest.TestCase):
    def test_only_explicit_instance_ids_select_drafts(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        admin = login(app, "admin")
        draft = app.create_agent("报告助手", login(app, "developer"))
        app.bots.bind(admin, "legacy", draft.agent_id, draft.version)
        instances = [
            ChannelInstance.create(
                admin,
                name="legacy",
                channel="feishu",
                application_id=app_id,
                method="websocket",
                credential_ref=uuid4(),
            )
            for app_id in ("legacy", "other")
        ]
        first, second = instances
        self.assertNotEqual(first.instance_id, second.instance_id)
        for instance in instances:
            self.assertEqual(instance.scope, admin.scope)
            self.assertFalse(instance.enabled)
            self.assertEqual(instance.revision, 1)
            self.assertNotIn("app_secret", asdict(instance))
            with app.storage.transaction() as tx:
                self.assertIsNone(instance.resolve_target(tx.agents))
                with self.assertRaises(LookupError):
                    replace(instance, enabled=True).resolve_target(tx.agents)
            app.bots.bind(login(app, "admin"), instance.instance_id, draft.agent_id, draft.version)
            with app.storage.transaction() as tx:
                self.assertEqual(
                    replace(instance, enabled=True).resolve_target(tx.agents),
                    BotBinding(draft.agent_id, draft.version),
                )

    def test_readable_config_rejects_plaintext_in_place_of_a_reference(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        instance = ChannelInstance.create(
            login(app, "admin"),
            name="X",
            channel="feishu",
            application_id="app",
            method="websocket",
            credential_ref=uuid4(),
        )
        record = asdict(instance)
        record["credential_ref"] = "synthetic-plaintext"
        with self.assertRaises(ValueError):
            ChannelInstance(**record)


class MemoryChannelStoreTests(channel_store_contract.ChannelStoreContract):
    def create_storage(self) -> MemoryStorage:
        return MemoryStorage()


class SQLiteChannelStoreTests(channel_store_contract.ChannelStoreContract):
    def create_storage(self) -> SQLiteStorage:
        path = Path(self.enterContext(TemporaryDirectory())) / "channels.sqlite"
        return SQLiteStorage(path)
