import re
from collections.abc import Iterator
from contextlib import contextmanager

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.interfaces.resources import (
    ProviderConfig,
    ProviderRevision,
    ResourceStore,
)
from agent_foundry.framework.interfaces.storage import Storage

from .providers import InvalidConfig, config_digest, validate_provider


class ResourceCatalog:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    @staticmethod
    def resolve_binding(
        resources: ResourceStore, scope: str, binding: tuple[str, int]
    ) -> ProviderRevision | None:
        """在已授权的装配事务内解析固定修订，不回退到最新模型。"""
        provider = resources.get_provider(scope, *binding)
        return provider if provider is not None and provider.enabled else None

    def _authorize(self, context: CallContext, action: AuditAction, resource_id: str) -> None:
        allowed = "resource.manage" in context.permissions
        valid_id = isinstance(resource_id, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]+", resource_id)
        target = resource_id if valid_id else "providers"
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                action,
                target,
                decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
            ),
        )
        if not allowed:
            raise PermissionError("缺少 resource.manage 权限")
        if not valid_id:
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    action,
                    target,
                    result=AuditResult.FAILURE,
                    reason_code=AuditReason.INVALID_CONFIG,
                ),
            )
            raise InvalidConfig("模型服务标识无效")

    @contextmanager
    def _operation(
        self, context: CallContext, action: AuditAction, resource_id: str
    ) -> Iterator[ResourceStore]:
        self._authorize(context, action, resource_id)
        target = resource_id
        try:
            with self._storage.transaction() as tx:
                yield tx.resources
                tx.audit.append(AuditEvent(context, action, target, result=AuditResult.SUCCESS))
        except Exception as error:
            match error:
                case InvalidConfig():
                    reason = AuditReason.INVALID_CONFIG
                case LookupError():
                    reason = AuditReason.NOT_FOUND
                case PermissionError():
                    reason = AuditReason.PERMISSION_DENIED
                case _:
                    reason = AuditReason.STORAGE_FAILURE
            record_audit(
                self._storage.transaction,
                AuditEvent(context, action, target, result=AuditResult.FAILURE, reason_code=reason),
            )
            raise

    @staticmethod
    def _append_provider(
        resources: ResourceStore,
        context: CallContext,
        resource_id: str,
        name: str,
        config: ProviderConfig,
        latest: ProviderRevision | None,
    ) -> ProviderRevision:
        provider = ProviderRevision(
            scope=context.scope,
            resource_id=resource_id,
            revision=1 if latest is None else latest.revision + 1,
            name=name,
            config=config,
            digest=config_digest(config),
            enabled=latest.enabled if latest is not None else True,
        )
        resources.append_provider(provider)
        return provider

    def authorize_test(self, context: CallContext, resource_id: str) -> None:
        self._authorize(context, AuditAction.PROVIDER_TEST, resource_id)

    def finish_test(
        self, context: CallContext, resource_id: str, reason: AuditReason | None
    ) -> None:
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                AuditAction.PROVIDER_TEST,
                resource_id,
                result=AuditResult.SUCCESS if reason is None else AuditResult.FAILURE,
                reason_code=reason,
            ),
        )

    def save_provider(
        self, context: CallContext, resource_id: str, name: str, config: ProviderConfig
    ) -> ProviderRevision:
        with self._operation(context, AuditAction.PROVIDER_SAVE, resource_id) as resources:
            validate_provider(name, config)
            latest = resources.latest_provider(context.scope, resource_id)
            return self._append_provider(resources, context, resource_id, name, config, latest)

    def list_providers(self, context: CallContext) -> tuple[ProviderRevision, ...]:
        with self._operation(context, AuditAction.PROVIDER_READ, "providers") as resources:
            return resources.list_providers(context.scope)

    def save_provider_revision(
        self,
        context: CallContext,
        resource_id: str,
        base_revision: int | None,
        name: str,
        config: ProviderConfig,
    ) -> ProviderRevision:
        with self._operation(context, AuditAction.PROVIDER_SAVE, resource_id) as resources:
            validate_provider(name, config)
            latest = resources.latest_provider(context.scope, resource_id)
            if base_revision is None:
                if latest is not None:
                    raise ValueError("模型服务已存在")
            elif latest is None:
                raise LookupError("模型服务不存在")
            elif type(base_revision) is not int or latest.revision != base_revision:
                raise ValueError("模型服务修订已过期")
            return self._append_provider(resources, context, resource_id, name, config, latest)

    def get_provider(
        self, context: CallContext, resource_id: str, revision: int
    ) -> ProviderRevision:
        with self._operation(context, AuditAction.PROVIDER_READ, resource_id) as resources:
            if type(revision) is not int or not 1 <= revision < 2**63:
                raise InvalidConfig("模型服务修订号须为 64 位有符号正整数")
            provider = resources.get_provider(context.scope, resource_id, revision)
            if provider is None:
                raise LookupError("模型服务修订不存在")
            return provider
