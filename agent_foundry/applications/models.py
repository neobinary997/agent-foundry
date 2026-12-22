import asyncio
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_foundry.framework.audit import AuditReason
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.execution import RuntimeRegistry
from agent_foundry.framework.interfaces.runtime import (
    Event,
    ProviderUnavailable,
    Request,
    RuntimeFailure,
)
from agent_foundry.framework.resources import ProviderConfig, ResourceCatalog
from agent_foundry.framework.resources import ProviderRevision as ProviderRevision


@dataclass(frozen=True, slots=True)
class ModelTestResult:
    resource_id: str
    revision: int
    request_id: str
    success: bool
    reason: str | None = None


class ModelManagement:
    def __init__(self, resources: ResourceCatalog, runtimes: RuntimeRegistry) -> None:
        self._resources = resources
        self._runtimes = runtimes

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

    async def test(self, context: CallContext, resource_id: str, revision: int) -> ModelTestResult:
        self._resources.authorize_test(context, resource_id)
        reason: AuditReason | None = None
        try:
            provider = self._resources.get_provider(context, resource_id, revision)
            if not provider.enabled or provider.config.protocol == "simulated":
                raise ProviderUnavailable("模型服务不可测试")
            runtime = self._runtimes.for_protocol(provider.config.protocol).for_turn()

            async def discard(event: Event) -> None:
                pass

            with TemporaryDirectory(prefix="foundry-probe-") as directory:
                request = Request(
                    request_id=context.request_id,
                    run_id=uuid4().hex,
                    session_id=uuid4().hex,
                    message="请仅回复 OK",
                    instructions="确认模型服务连接。",
                    agent_revision="connection-test",
                    application_revision="connection-test",
                    provider_revision=f"{resource_id}:{revision}",
                    configuration_fingerprint=provider.digest,
                    workdir=Path(directory),
                    provider=provider.config,
                )
                async with asyncio.timeout(60):
                    result = await runtime.execute(request, discard)
                if not result.reply.strip():
                    raise RuntimeFailure("模型未返回内容")
        except LookupError:
            reason = AuditReason.NOT_FOUND
        except ValueError:
            reason = AuditReason.INVALID_CONFIG
        except ProviderUnavailable:
            reason = AuditReason.MODEL_UNAVAILABLE
        except TimeoutError:
            reason = AuditReason.RUN_TIMEOUT
        except (RuntimeFailure, OSError):
            reason = AuditReason.ENGINE_FAILURE
        self._resources.finish_test(context, resource_id, reason)
        return ModelTestResult(
            resource_id,
            revision,
            context.request_id,
            reason is None,
            None if reason is None else reason.value,
        )
