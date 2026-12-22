from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    protocol: str
    model: str
    endpoint: str
    credential_ref: str


@dataclass(frozen=True, slots=True)
class ProviderRevision:
    scope: str
    resource_id: str
    revision: int
    name: str
    config: ProviderConfig
    digest: str
    enabled: bool = True


class ResourceStore(Protocol):
    def list_providers(self, scope: str) -> tuple[ProviderRevision, ...]: ...

    def get_provider(
        self, scope: str, resource_id: str, revision: int
    ) -> ProviderRevision | None: ...

    def latest_provider(self, scope: str, resource_id: str) -> ProviderRevision | None: ...

    def append_provider(self, provider: ProviderRevision) -> None: ...
