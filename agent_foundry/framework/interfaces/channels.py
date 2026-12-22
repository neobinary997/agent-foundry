from dataclasses import dataclass
from typing import Protocol
from uuid import UUID, uuid4

from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.interfaces.agents import AgentStore, BotBinding


@dataclass(frozen=True, slots=True)
class ChannelInstance:
    """已保存的配置。enabled 是启用意图，连接状态和明文凭据不随配置读回。"""

    instance_id: str
    scope: str
    name: str
    channel: str
    application_id: str
    method: str
    credential_ref: UUID
    revision: int = 1
    enabled: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.credential_ref, UUID):
            raise ValueError("实例仅接受凭据引用")
        if not valid_identifier(self.instance_id) or not valid_identifier(self.channel):
            raise ValueError("无效的实例或渠道标识")
        if not all(
            CallContext.valid_identity_field(value)
            for value in (self.scope, self.name, self.application_id, self.method)
        ):
            raise ValueError("渠道配置不完整")
        if type(self.revision) is not int or self.revision < 1 or type(self.enabled) is not bool:
            raise ValueError("配置修订或启用意图无效")

    def validate_update(self, previous: "ChannelInstance") -> None:
        if (
            self.instance_id != previous.instance_id
            or self.scope != previous.scope
            or self.channel != previous.channel
            or self.application_id != previous.application_id
            or self.revision != previous.revision + 1
        ):
            raise ValueError("不可替换实例归属或覆盖其他修订")

    @classmethod
    def create(
        cls,
        context: CallContext,
        *,
        name: str,
        channel: str,
        application_id: str,
        method: str,
        credential_ref: UUID,
    ) -> "ChannelInstance":
        return cls(
            uuid4().hex, context.scope, name, channel, application_id, method, credential_ref
        )

    def resolve_target(self, agents: AgentStore) -> BotBinding | None:
        """#213 的 bot_id 只取 instance_id，历史绑定须另行显式核对和关联。"""
        target = agents.get_bot_binding(self.scope, self.instance_id)
        if self.enabled and target is None:
            raise LookupError("已启用的渠道实例缺少目标")
        return target


class ChannelStore(Protocol):
    """与 AgentStore 和审计共用事务。写入启用配置前须在事务内 resolve_target。"""

    def save_credential(self, ref: UUID, ciphertext: bytes) -> None:
        """每次存入使用新引用，拒绝覆盖既有密文。"""
        ...

    def get_credential(self, ref: UUID) -> bytes | None: ...

    def delete_credential(self, ref: UUID) -> None:
        """仅允许删除已无实例引用的密文。"""
        ...

    def get_instance(self, scope: str, instance_id: str) -> ChannelInstance | None: ...

    def list_instances(self, scope: str) -> tuple[ChannelInstance, ...]: ...

    def enabled_instances(self) -> tuple[ChannelInstance, ...]:
        """仅供装配入口恢复整个部署内的连接。"""
        ...

    def find_application(self, channel: str, application_id: str) -> ChannelInstance | None:
        """供可信身份源按应用定位实例。管理读取须另按范围隔离。"""
        ...

    def insert_instance(self, instance: ChannelInstance) -> None:
        """部署内 instance_id 和 (channel, application_id) 分别唯一，冲突拒绝。"""
        ...

    def update_instance(self, instance: ChannelInstance) -> None:
        """原子核对当前配置和 validate_update，拒绝过期写入。"""
        ...

    def list_mappings(self, scope: str, instance_id: str) -> tuple[tuple[str, str], ...]:
        """每项为外部用户标识和内部员工账号，不含权限。"""
        ...

    def get_mapping(self, scope: str, instance_id: str, external_id: str) -> str | None: ...

    def change_mapping(
        self,
        scope: str,
        instance_id: str,
        external_id: str,
        *,
        expected: str | None,
        account: str | None,
    ) -> None:
        """原子核对原账号，expected 为空只允许新增，account 为空表示解绑。"""
        ...
