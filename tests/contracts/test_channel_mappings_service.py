from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.framework.channel_mappings import ChannelMappings
from agent_foundry.storage.memory import MemoryStorage
from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import channel_mapping_contract


class MemoryMappingTests(channel_mapping_contract.MappingServiceContract):
    def create_storage(self) -> MemoryStorage:
        return MemoryStorage()


class SQLiteMappingTests(channel_mapping_contract.MappingServiceContract):
    def create_storage(self) -> SQLiteStorage:
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / "mappings.sqlite"
        return SQLiteStorage(self.path)

    def test_reopen_restores_mapping(self) -> None:
        self.mappings.bind(self.admin, self.instance.instance_id, "sender", "tester")
        reopened = SQLiteStorage(self.path)
        self.addCleanup(reopened.close)
        mappings = ChannelMappings(reopened, self.source.employee_exists)
        self.assertEqual(
            mappings.list(self.admin, self.instance.instance_id), (("sender", "tester"),)
        )
