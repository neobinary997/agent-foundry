from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.resources import ProviderConfig, ProviderRevision, ResourceCatalog


class ModelManagement:
    def __init__(self, resources: ResourceCatalog) -> None:
        self._resources = resources

    def save(
        self, context: CallContext, resource_id: str, name: str, config: ProviderConfig
    ) -> ProviderRevision:
        return self._resources.save_provider(context, resource_id, name, config)

    def get(self, context: CallContext, resource_id: str, revision: int) -> ProviderRevision:
        return self._resources.get_provider(context, resource_id, revision)

    def select(self, context: CallContext, resource_id: str, revision: int) -> tuple[str, int]:
        provider = self.get(context, resource_id, revision)
        if not provider.enabled:
            raise ValueError("模型服务已停用")
        return provider.resource_id, provider.revision
