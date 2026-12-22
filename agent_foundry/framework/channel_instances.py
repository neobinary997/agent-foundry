from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from uuid import uuid4

from agent_foundry.framework.audit import AuditAction, AuditEvent, AuditResult, append_audit
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.channel_credentials import ChannelCredentials
from agent_foundry.framework.channel_operations import manage_channel
from agent_foundry.framework.interfaces.agents import BotBinding
from agent_foundry.framework.interfaces.channels import ChannelInstance
from agent_foundry.framework.interfaces.storage import Storage, Transaction


@dataclass(frozen=True, slots=True)
class ChannelView:
    instance_id: str
    name: str
    channel: str
    application_id: str
    method: str
    revision: int
    enabled: bool
    target: BotBinding | None
    credential_configured: bool


def _view(tx: Transaction, instance: ChannelInstance) -> ChannelView:
    return ChannelView(
        instance.instance_id,
        instance.name,
        instance.channel,
        instance.application_id,
        instance.method,
        instance.revision,
        instance.enabled,
        instance.resolve_target(tx.agents),
        tx.channels.get_credential(instance.credential_ref) is not None,
    )


def _require(tx: Transaction, context: CallContext, instance_id: str) -> ChannelInstance:
    instance = tx.channels.get_instance(context.scope, instance_id)
    if instance is None:
        raise LookupError("渠道实例不存在")
    return instance


class ChannelInstances:
    def __init__(
        self,
        storage: Storage,
        vault: ChannelCredentials,
        validate: Callable[[str, str, Mapping[str, str]], None],
    ) -> None:
        self._storage = storage
        self._vault = vault
        self._validate = validate

    def create(
        self,
        context: CallContext,
        *,
        name: str,
        channel: str,
        application_id: str,
        method: str,
        credentials: Mapping[str, str],
    ) -> ChannelView:
        instance_id = uuid4().hex

        def save(tx: Transaction) -> ChannelView:
            instance = ChannelInstance(
                instance_id, context.scope, name, channel, application_id, method, uuid4()
            )
            values = dict(credentials)
            if "application_id" in values:
                raise ValueError("凭据不能覆盖应用标识")
            self._validate(channel, method, {"application_id": application_id, **values})
            self._vault.save(tx.channels, instance, values)
            tx.channels.insert_instance(instance)
            return _view(tx, instance)

        return manage_channel(self._storage, context, AuditAction.CHANNEL_CREATE, instance_id, save)

    def get(self, context: CallContext, instance_id: str) -> ChannelView:
        return manage_channel(
            self._storage,
            context,
            AuditAction.CHANNEL_READ,
            instance_id,
            lambda tx: _view(tx, _require(tx, context, instance_id)),
        )

    def list(self, context: CallContext) -> tuple[ChannelView, ...]:
        def read(tx: Transaction) -> tuple[ChannelView, ...]:
            return tuple(_view(tx, item) for item in tx.channels.list_instances(context.scope))

        return manage_channel(
            self._storage, context, AuditAction.CHANNEL_READ, "channel_instances", read
        )

    def update(
        self,
        context: CallContext,
        instance_id: str,
        *,
        revision: int,
        name: str | None = None,
        channel: str | None = None,
        application_id: str | None = None,
        method: str | None = None,
        enabled: bool | None = None,
        credentials: Mapping[str, str] | None = None,
    ) -> ChannelView:
        def save(tx: Transaction) -> ChannelView:
            previous = _require(tx, context, instance_id)
            if type(revision) is not int or revision != previous.revision:
                raise ValueError("请基于最新配置修订更新")
            if (channel is not None and channel != previous.channel) or (
                application_id is not None and application_id != previous.application_id
            ):
                raise ValueError("渠道类型和应用标识不可替换")
            changes = {k: v for k, v in (credentials or {}).items() if v != ""}
            if "application_id" in changes:
                raise ValueError("凭据不能覆盖应用标识")
            instance = replace(
                previous,
                name=previous.name if name is None else name,
                method=previous.method if method is None else method,
                enabled=previous.enabled if enabled is None else enabled,
                credential_ref=uuid4() if changes else previous.credential_ref,
                revision=revision + 1,
            )
            # 单独停用不依赖凭据，密钥不可用时仍能切断接入。
            if enabled is not False or changes or name is not None or method is not None:
                values = self._vault.load(tx.channels, previous) | changes
                self._validate(
                    instance.channel,
                    instance.method,
                    {"application_id": instance.application_id, **values},
                )
                if changes:
                    self._vault.save(tx.channels, instance, values)
            tx.channels.update_instance(instance)
            if changes:
                tx.channels.delete_credential(previous.credential_ref)
                append_audit(
                    tx,
                    AuditEvent(
                        context,
                        AuditAction.CHANNEL_CREDENTIAL_REPLACE,
                        instance_id,
                        result=AuditResult.SUCCESS,
                    ),
                )
            return _view(tx, instance)

        return manage_channel(self._storage, context, AuditAction.CHANNEL_UPDATE, instance_id, save)
