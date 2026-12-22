import unittest
from dataclasses import asdict, replace
from uuid import uuid4

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.agents import AgentStore, BotBinding
from agent_foundry.framework.interfaces.channels import ChannelInstance, ChannelStore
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


class SampleChannelStoreTests(channel_store_contract.ChannelStoreContract):
    def create_store(self) -> ChannelStore:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        return SampleStore(self.enterContext(app.storage.transaction()).agents)


class SampleStore:
    """C2、C3 落地前供契约测试使用的事务内样本。"""

    def __init__(self, agents: AgentStore) -> None:
        self.agents = agents
        self.instances: dict[str, ChannelInstance] = {}
        self.mappings: dict[str, dict[str, str]] = {}

    def get_instance(self, scope: str, instance_id: str) -> ChannelInstance | None:
        item = self.instances.get(instance_id)
        return item if item is not None and item.scope == scope else None

    def list_instances(self, scope: str) -> tuple[ChannelInstance, ...]:
        return tuple(item for item in self.instances.values() if item.scope == scope)

    def find_application(self, channel: str, application_id: str) -> ChannelInstance | None:
        return next(
            (
                item
                for item in self.instances.values()
                if (item.channel, item.application_id) == (channel, application_id)
            ),
            None,
        )

    def insert_instance(self, instance: ChannelInstance) -> None:
        if instance.enabled or instance.revision != 1:
            raise ValueError("初始实例必须停用且修订为 1")
        if instance.instance_id in self.instances or self.find_application(
            instance.channel, instance.application_id
        ):
            raise ValueError("重复实例")
        self.instances[instance.instance_id] = instance
        self.mappings[instance.instance_id] = {}

    def update_instance(self, instance: ChannelInstance) -> None:
        instance.validate_update(self.instances[instance.instance_id])
        instance.resolve_target(self.agents)
        self.instances[instance.instance_id] = instance

    def _accounts(self, scope: str, instance_id: str) -> dict[str, str]:
        if self.get_instance(scope, instance_id) is None:
            raise LookupError
        return self.mappings[instance_id]

    def list_mappings(self, scope: str, instance_id: str) -> tuple[tuple[str, str], ...]:
        return tuple(self._accounts(scope, instance_id).items())

    def get_mapping(self, scope: str, instance_id: str, external_id: str) -> str | None:
        return self._accounts(scope, instance_id).get(external_id)

    def change_mapping(
        self,
        scope: str,
        instance_id: str,
        external_id: str,
        *,
        expected: str | None,
        account: str | None,
    ) -> None:
        accounts = self._accounts(scope, instance_id)
        if accounts.get(external_id) != expected:
            raise ValueError("映射冲突")
        if account is None:
            del accounts[external_id]
        else:
            accounts[external_id] = account
