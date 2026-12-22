from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING
from uuid import UUID

from agent_foundry.framework.interfaces.channels import ChannelInstance

if TYPE_CHECKING:
    from .storage import _Transaction


@dataclass(frozen=True, slots=True)
class ChannelRecords:
    instances: dict[str, ChannelInstance] = field(default_factory=dict)
    credentials: dict[UUID, bytes] = field(default_factory=dict, repr=False)
    mappings: dict[tuple[str, str], str] = field(default_factory=dict, repr=False)


class MemoryChannels:
    def __init__(self, transaction: "_Transaction", records: ChannelRecords) -> None:
        self._transaction = transaction
        self._snapshot = records
        self._records = records

    def merge(self, current: ChannelRecords) -> ChannelRecords:
        if self._records is self._snapshot:
            return current
        if current is not self._snapshot:
            raise ValueError("渠道数据已被并发修改")
        return self._records

    def save_credential(self, ref: UUID, ciphertext: bytes) -> None:
        if self.get_credential(ref) is not None:
            raise ValueError("凭据引用重复")
        if not isinstance(ciphertext, bytes) or not ciphertext:
            raise ValueError("无效的凭据密文")
        self._records = replace(
            self._records, credentials=self._records.credentials | {ref: ciphertext}
        )

    def get_credential(self, ref: UUID) -> bytes | None:
        self._transaction._check_open()
        return self._records.credentials.get(ref)

    def delete_credential(self, ref: UUID) -> None:
        self._transaction._check_open()
        if any(item.credential_ref == ref for item in self._records.instances.values()):
            raise ValueError("凭据仍在使用")
        credentials = self._records.credentials.copy()
        credentials.pop(ref, None)
        self._records = replace(self._records, credentials=credentials)

    def get_instance(self, scope: str, instance_id: str) -> ChannelInstance | None:
        self._transaction._check_open()
        instance = self._records.instances.get(instance_id)
        return instance if instance is not None and instance.scope == scope else None

    def list_instances(self, scope: str) -> tuple[ChannelInstance, ...]:
        self._transaction._check_open()
        return tuple(item for item in self._records.instances.values() if item.scope == scope)

    def enabled_instances(self) -> tuple[ChannelInstance, ...]:
        self._transaction._check_open()
        return tuple(item for item in self._records.instances.values() if item.enabled)

    def find_application(self, channel: str, application_id: str) -> ChannelInstance | None:
        self._transaction._check_open()
        return next(
            (
                item
                for item in self._records.instances.values()
                if (item.channel, item.application_id) == (channel, application_id)
            ),
            None,
        )

    def _save(self, instance: ChannelInstance) -> None:
        if self.get_credential(instance.credential_ref) is None:
            raise ValueError("凭据不存在")
        instances = self._records.instances | {instance.instance_id: instance}
        self._records = replace(self._records, instances=instances)

    def insert_instance(self, instance: ChannelInstance) -> None:
        self._transaction._check_open()
        if instance.enabled or instance.revision != 1:
            raise ValueError("初始实例必须停用且修订为 1")
        if instance.instance_id in self._records.instances or self.find_application(
            instance.channel, instance.application_id
        ):
            raise ValueError("重复实例")
        self._save(instance)

    def _require_instance(self, scope: str, instance_id: str) -> ChannelInstance:
        instance = self.get_instance(scope, instance_id)
        if instance is None:
            raise LookupError("渠道实例不存在")
        return instance

    def update_instance(self, instance: ChannelInstance) -> None:
        instance.validate_update(self._require_instance(instance.scope, instance.instance_id))
        instance.resolve_target(self._transaction.agents)
        self._save(instance)

    def list_mappings(self, scope: str, instance_id: str) -> tuple[tuple[str, str], ...]:
        self._require_instance(scope, instance_id)
        return tuple(
            (external_id, account)
            for (key, external_id), account in self._records.mappings.items()
            if key == instance_id
        )

    def get_mapping(self, scope: str, instance_id: str, external_id: str) -> str | None:
        self._require_instance(scope, instance_id)
        return self._records.mappings.get((instance_id, external_id))

    def change_mapping(
        self,
        scope: str,
        instance_id: str,
        external_id: str,
        *,
        expected: str | None,
        account: str | None,
    ) -> None:
        if self.get_mapping(scope, instance_id, external_id) != expected or (
            expected is None and account is None
        ):
            raise ValueError("映射冲突")
        mappings = self._records.mappings.copy()
        if account is None:
            del mappings[instance_id, external_id]
        else:
            mappings[instance_id, external_id] = account
        self._records = replace(self._records, mappings=mappings)
