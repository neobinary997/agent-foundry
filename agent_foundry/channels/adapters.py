from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from agent_foundry.applications.direct_chat import DirectChat
from agent_foundry.framework.authorization import CallContext

from .identity import ExternalIdentity, validate_channel


@dataclass(frozen=True, slots=True)
class ConfigField:
    name: str
    label: str
    sensitive: bool = False


@dataclass(frozen=True, slots=True)
class ChannelType:
    channel: str
    methods: tuple[str, ...]
    fields: tuple[ConfigField, ...]

    def __post_init__(self) -> None:
        validate_channel(self.channel)
        names = {item.name for item in self.fields}
        if not self.methods or len(names) != len(self.fields) or "application_id" not in names:
            raise ValueError("渠道声明缺失接入方式、应用标识或字段重复")

    def validate(self, method: str, fields: Mapping[str, str]) -> None:
        """校验完整输入，读取表单时仅返回声明。"""
        if method not in self.methods or fields.keys() != {item.name for item in self.fields}:
            raise ValueError("不支持的渠道接入方式或配置字段")
        if not all(CallContext.valid_identity_field(value) for value in fields.values()):
            raise ValueError("渠道配置字段为空或含首尾空白")


class ChannelEndpoint(Protocol):
    """仅暴露已提交实例中适配器使用的字段。"""

    @property
    def instance_id(self) -> str: ...

    @property
    def channel(self) -> str: ...

    @property
    def application_id(self) -> str: ...

    @property
    def method(self) -> str: ...

    @property
    def enabled(self) -> bool: ...


class ChannelStatus(StrEnum):
    DISABLED = "disabled"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    FAILED = "failed"


class ChannelFailure(StrEnum):
    AUTHENTICATION = "authentication"
    CONFIGURATION = "configuration"
    DISCONNECTED = "disconnected"


@dataclass(frozen=True, slots=True)
class ChannelUpdate:
    """失败只传安全分类，管理器据此决定是否重连。"""

    status: ChannelStatus
    failure: ChannelFailure | None = None

    def __post_init__(self) -> None:
        if self.status == ChannelStatus.FAILED:
            if not isinstance(self.failure, ChannelFailure):
                raise ValueError("连接失败需要安全原因码")
        elif self.failure is not None:
            raise ValueError("非失败状态不能指定失败原因")


@dataclass(frozen=True, slots=True, repr=False)
class AuthenticatedMessage:
    """传输层须先认证来源，只提交已核实的单聊文本事件。"""

    application_id: str
    external_id: str
    chat_id: str
    event_id: str
    message_id: str
    text: str


@dataclass(frozen=True, slots=True, repr=False)
class ChannelEvent:
    identity: ExternalIdentity
    chat: DirectChat
    message: AuthenticatedMessage

    @classmethod
    def from_authenticated(
        cls, endpoint: ChannelEndpoint, message: AuthenticatedMessage
    ) -> "ChannelEvent":
        if (
            message.application_id != endpoint.application_id
            or not CallContext.valid_identity_field(message.event_id)
            or not CallContext.valid_identity_field(message.message_id)
        ):
            raise ValueError("事件与接入应用不符或缺少标识")
        identity = ExternalIdentity(endpoint.channel, endpoint.application_id, message.external_id)
        chat = DirectChat(endpoint.channel, endpoint.instance_id, message.chat_id)
        return cls(identity, chat, message)


class TransportConnection(Protocol):
    def send_final(self, chat_id: str, text: str) -> str: ...

    def stop(self) -> None: ...


class ChannelTransport(Protocol):
    def test_connection(self, method: str, fields: Mapping[str, str]) -> None:
        """仅验证连通性和认证，不订阅事件。"""
        ...

    def start(
        self,
        method: str,
        fields: Mapping[str, str],
        receive: Callable[[AuthenticatedMessage], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> TransportConnection:
        """每次创建独立连接。只在认证成功后通知已连接并接收事件。"""
        ...


@dataclass(frozen=True, slots=True)
class ChannelConnection:
    endpoint: ChannelEndpoint
    transport: TransportConnection = field(repr=False)

    def send_final(self, event: ChannelEvent, text: str) -> str:
        if event != ChannelEvent.from_authenticated(self.endpoint, event.message):
            raise ValueError("回复目标与原始事件不符")
        return self.transport.send_final(event.chat.chat_id, text)

    def stop(self) -> None:
        self.transport.stop()


@dataclass(frozen=True, slots=True)
class ChannelAdapter:
    spec: ChannelType
    transport: ChannelTransport = field(repr=False)

    def _fields(self, endpoint: ChannelEndpoint, credentials: Mapping[str, str]) -> dict[str, str]:
        if endpoint.channel != self.spec.channel or "application_id" in credentials:
            raise ValueError("渠道或应用标识不符")
        fields = {"application_id": endpoint.application_id, **credentials}
        self.spec.validate(endpoint.method, fields)
        return fields

    def test_connection(self, endpoint: ChannelEndpoint, credentials: Mapping[str, str]) -> None:
        self.transport.test_connection(endpoint.method, self._fields(endpoint, credentials))

    def start(
        self,
        endpoint: ChannelEndpoint,
        credentials: Mapping[str, str],
        receive: Callable[[ChannelEvent], None],
        notify: Callable[[ChannelUpdate], None],
    ) -> ChannelConnection:
        if not endpoint.enabled:
            raise ValueError("渠道实例已停用")
        fields = self._fields(endpoint, credentials)

        def deliver(message: AuthenticatedMessage) -> None:
            receive(ChannelEvent.from_authenticated(endpoint, message))

        return ChannelConnection(
            endpoint, self.transport.start(endpoint.method, fields, deliver, notify)
        )


class ChannelRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, ChannelAdapter] = {}

    def register(self, spec: ChannelType, transport: ChannelTransport) -> None:
        if spec.channel in self._adapters:
            raise ValueError("渠道类型已登记")
        self._adapters[spec.channel] = ChannelAdapter(spec, transport)

    def resolve(self, channel: str) -> ChannelAdapter:
        return self._adapters[channel]

    def types(self) -> tuple[ChannelType, ...]:
        return tuple(adapter.spec for adapter in self._adapters.values())
