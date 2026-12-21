from agent_foundry.framework.interfaces.storage import Storage
from agent_foundry.storage.memory import MemoryStorage
from tests.contracts import provider_contract


class MemoryProviderContract(provider_contract.ProviderContract):
    def create_storage(self) -> Storage:
        return MemoryStorage()
