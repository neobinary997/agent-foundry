from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.storage.sqlite import SQLiteStorage
from tests.contracts import provider_contract


class SQLiteProviderContract(provider_contract.ProviderContract):
    def create_storage(self) -> SQLiteStorage:
        directory = self.enterContext(TemporaryDirectory())
        storage = SQLiteStorage(Path(directory) / "providers.sqlite")
        self.addCleanup(storage.close)
        return storage
