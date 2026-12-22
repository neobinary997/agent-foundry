from uuid import uuid4

from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.resources import ProviderConfig, ResourceCatalog
from agent_foundry.framework.resources import ProviderRevision as ProviderRevision


class ModelManagement:
    def __init__(self, resources: ResourceCatalog) -> None:
        self._resources = resources

    def save(
        self, context: CallContext, resource_id: str, name: str, config: ProviderConfig
    ) -> ProviderRevision:
        return self._resources.save_provider(context, resource_id, name, config)

    def list(self, context: CallContext) -> tuple[ProviderRevision, ...]:
        return self._resources.list_providers(context)

    def save_revision(
        self,
        context: CallContext,
        *,
        base: tuple[str, int] | None,
        name: str,
        protocol: str,
        model: str,
        endpoint: str,
        credential_ref: str,
    ) -> ProviderRevision:
        resource_id, revision = base if base is not None else (uuid4().hex, None)
        return self._resources.save_provider_revision(
            context,
            resource_id,
            revision,
            name,
            ProviderConfig(protocol, model, endpoint, credential_ref),
        )

    def get(self, context: CallContext, resource_id: str, revision: int) -> ProviderRevision:
        return self._resources.get_provider(context, resource_id, revision)

    def select(self, context: CallContext, resource_id: str, revision: int) -> tuple[str, int]:
        provider = self.get(context, resource_id, revision)
        if not provider.enabled:
            raise ValueError("模型服务已停用")
        return provider.resource_id, provider.revision
