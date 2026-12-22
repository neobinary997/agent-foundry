import asyncio
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Never, overload

from .applications import Handler, HandlerRegistry
from .applications.audit import AuditQueryService
from .applications.debug import DebugResult, DebugService
from .applications.direct_chat import ChatDebug
from .applications.drafts import DraftManagement
from .applications.history import HistoryQueryService
from .applications.models import ModelManagement
from .channels import ExternalIdentity, IdentitySource, MockIdentitySource, dispatch
from .channels.adapters import ChannelRegistry
from .channels.connections import ChannelConnections, ChannelOptions, EventHandler, ManagedEndpoint
from .channels.feishu import FeishuEventDeduplicator, FeishuTransport
from .channels.feishu.adapter import FEISHU
from .channels.feishu.chat import FeishuChat
from .channels.identity import DenialReason, validate_channel
from .channels.mock_identity import DEVELOPMENT_SCOPE
from .framework.agents import AgentFactory, AgentService, Draft, DraftAgent, SessionAgent
from .framework.agents.bots import BotBindings
from .framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from .framework.authorization import CallContext, PrincipalKind
from .framework.authorization.service import GrantService
from .framework.channel_credentials import ChannelCredentials, CredentialUnavailable
from .framework.channel_instances import ChannelInstances
from .framework.channel_mappings import ChannelMappings
from .framework.execution import RuntimeRegistry
from .framework.execution.recovery import recover_interrupted_runs
from .framework.execution.submission import PendingRuns
from .framework.interfaces.agents import DEFAULT_APPLICATION_REVISION, DraftChanges
from .framework.interfaces.channels import ChannelInstance
from .framework.interfaces.storage import Storage
from .framework.interfaces.submission import ExecutorUnconfirmed, RunEvent, RunView
from .framework.resources import ResourceCatalog
from .framework.sessions import HistoryService
from .runtimes.sdk import SDKRuntime
from .runtimes.simulated import SimulatedRuntime
from .storage.memory import MemoryStorage
from .storage.sqlite import SQLiteInitializationError, SQLiteStorage


class StorageBackend(StrEnum):
    MEMORY = "memory"
    SQLITE = "sqlite"
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"


class StorageUnavailable(RuntimeError):
    """所选存储后端不可用，必须拒绝启动。"""


class _UnconfiguredHost:
    def identify(self, host_context: object) -> None:
        return None


@dataclass(frozen=True, slots=True)
class Application[Host]:
    storage: Storage
    runtimes: RuntimeRegistry
    identity_source: IdentitySource[Host]
    handlers: HandlerRegistry = field(default_factory=HandlerRegistry)
    _pending: PendingRuns = field(default_factory=PendingRuns, repr=False)
    _require_persistent_audit: bool = False

    _credentials: ChannelCredentials = field(
        default_factory=lambda: ChannelCredentials(None), repr=False
    )
    _channel_options: ChannelOptions = field(default_factory=ChannelOptions, repr=False)
    adapters: ChannelRegistry = field(init=False, repr=False)
    _connections: ChannelConnections = field(init=False, repr=False)
    chats: ChatDebug = field(init=False, repr=False, compare=False)
    feishu_events: FeishuEventDeduplicator = field(
        default_factory=FeishuEventDeduplicator, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        adapters = self._channel_options.adapters
        if adapters is None:
            adapters = ChannelRegistry()
            adapters.register(FEISHU, FeishuTransport(record_denial=self.record_adapter_denial))
        object.__setattr__(self, "adapters", adapters)
        if isinstance(self.identity_source, MockIdentitySource):
            source = self.identity_source.with_mappings(self._lookup_employee)
            object.__setattr__(self, "identity_source", source)
        chats = ChatDebug(
            self.debug,
            self.bots.resolve,
            lambda actor, channel: self.record_channel_denial(
                channel, actor.request_id, "permission_denied", actor
            ),
        )
        object.__setattr__(self, "chats", chats)
        receivers: dict[str, EventHandler] = {}
        if isinstance(self.identity_source, MockIdentitySource) and self._pending.can_deliver_reply:
            chat = FeishuChat(
                self.identity_source,
                chats,
                self.debug,
                self.feishu_events,
                self.record_adapter_denial,
                self._record_delivery,
            )
            receivers[FEISHU.channel] = self._pending.reading()(chat.receive)
        connections = ChannelConnections(
            self._load_credentials,
            adapters,
            self._channel_options,
            receivers,
            self._channel_enabled,
        )
        object.__setattr__(self, "_connections", connections)
        with self.storage.transaction() as tx:
            instances = tx.channels.enabled_instances()
        for instance in instances:
            connections.apply(instance)

    @staticmethod
    def _matches(endpoint: ManagedEndpoint, instance: ChannelInstance) -> bool:
        return (
            instance.instance_id == endpoint.instance_id
            and instance.credential_ref == endpoint.credential_ref
            and instance.method == endpoint.method
            and instance.enabled == endpoint.enabled
        )

    def _channel_enabled(self, endpoint: ManagedEndpoint) -> bool:
        with self.storage.transaction() as tx:
            instance = tx.channels.find_application(endpoint.channel, endpoint.application_id)
            return instance is not None and instance.enabled and self._matches(endpoint, instance)

    def _load_credentials(self, endpoint: ManagedEndpoint) -> dict[str, str]:
        with self.storage.transaction() as tx:
            instance = tx.channels.find_application(endpoint.channel, endpoint.application_id)
            if instance is None or not self._matches(endpoint, instance):
                raise ValueError("实例配置已变更")
            instance.resolve_target(tx.agents)
            try:
                return self._credentials.load(tx.channels, instance)
            except CredentialUnavailable:
                raise ValueError("渠道凭据不可用") from None

    def _lookup_employee(self, identity: ExternalIdentity) -> tuple[str, str | None] | None:
        with self.storage.transaction() as tx:
            instance = tx.channels.find_application(identity.channel, identity.application_id)
            if instance is None:
                return None
            account = tx.channels.get_mapping(
                instance.scope, instance.instance_id, identity.external_id
            )
            return instance.scope, account

    def _validate_channel(self, channel: str, method: str, fields: Mapping[str, str]) -> None:
        try:
            adapter = self.adapters.resolve(channel)
        except KeyError:
            raise ValueError("渠道类型未登记") from None
        adapter.spec.validate(method, fields)

    @property
    def channels(self) -> ChannelInstances:
        return ChannelInstances(
            self.storage, self._credentials, self._validate_channel, self._connections
        )

    @property
    def mappings(self) -> ChannelMappings:
        if not isinstance(self.identity_source, MockIdentitySource):
            raise RuntimeError("未配置员工目录")
        return ChannelMappings(self.storage, self.identity_source.employee_exists)

    def _factory(self) -> AgentFactory:
        return AgentFactory(
            self.storage,
            self.runtimes,
            self.handlers.requirements,
            self.handlers.prepare,
            self._pending,
            self.handlers.verify,
        )

    @property
    def bots(self) -> BotBindings:
        return BotBindings(self.storage)

    @property
    def grants(self) -> GrantService:
        return GrantService(self.storage)

    @property
    def audit(self) -> AuditQueryService:
        return AuditQueryService(self.storage)

    @property
    def history(self) -> HistoryService:
        return HistoryService(self.storage, require_persistent_audit=self._require_persistent_audit)

    @property
    def history_query(self) -> HistoryQueryService:
        return HistoryQueryService(self.history)

    @property
    def resources(self) -> ResourceCatalog:
        return ResourceCatalog(self.storage)

    @property
    def drafts(self) -> DraftManagement:
        return DraftManagement(AgentService(self.storage), self.runtimes)

    @property
    def models(self) -> ModelManagement:
        return ModelManagement(self.resources, self.runtimes)

    @property
    def debug(self) -> DebugService:
        return DebugService(self.get_draft_agent, self.get_session_agent, self.wait)

    def _record_delivery(
        self, actor: CallContext, instance_id: str, run: DebugResult | None, sent: bool
    ) -> None:
        record_audit(
            self.storage.transaction,
            AuditEvent(
                actor,
                AuditAction.CHANNEL_ACCESS,
                instance_id,
                result=AuditResult.SUCCESS if sent else AuditResult.FAILURE,
                reason_code=None if sent else AuditReason.REPLY_UNAVAILABLE,
                session_id=run.session_id if run else None,
                run_id=run.run_id if run else None,
            ),
        )

    def record_adapter_denial(
        self,
        channel: str,
        request_id: str,
        reason: DenialReason,
        application_id: str,
        context: CallContext | None = None,
    ) -> None:
        # 应用标识来自适配器的可信配置，不能从被拒事件中提取。
        if context is None and self._connections.closed:
            return
        with self.storage.transaction() as tx:
            instance = tx.channels.find_application(channel, application_id)
        if instance is None:
            self.record_channel_denial(channel, request_id, reason)
            return
        actor = context or CallContext(
            PrincipalKind.SERVICE, channel, instance.scope, frozenset(), request_id
        )
        self.record_channel_denial(
            channel, request_id, reason, actor, instance_id=instance.instance_id
        )

    def record_channel_denial(
        self,
        channel: str,
        request_id: str,
        reason: DenialReason,
        context: CallContext | None = None,
        *,
        instance_id: str | None = None,
    ) -> None:
        validate_channel(channel)
        # 验证前只能记录作出拒绝决定的渠道，不能把输入中的账号当作操作者。
        actor = context or CallContext(
            PrincipalKind.SERVICE, channel, DEVELOPMENT_SCOPE, frozenset(), request_id
        )
        record_audit(
            self.storage.transaction,
            AuditEvent(
                actor,
                AuditAction.CHANNEL_ACCESS,
                instance_id or channel,
                decision=AuditDecision.DENY,
                reason_code=AuditReason(reason),
            ),
        )

    def close(self) -> None:
        """停止接收执行，最后一轮清理完毕后关闭资源。"""
        self._connections.close()
        shutdown = self._pending.close(self._close_resources)
        if shutdown.done():
            shutdown.result()

    async def aclose(self) -> None:
        """等待所有执行及其工作目录清理完毕，再返回。"""
        self._connections.close()
        shutdown = self._pending.close(self._close_resources)
        await asyncio.shield(asyncio.wrap_future(shutdown))

    def _close_resources(self) -> None:
        try:
            self.runtimes.close()
        finally:
            self.storage.close()

    def create_agent(self, name: str, context: CallContext) -> Draft:
        return AgentService(self.storage).create_agent(name, context)

    def save_draft(self, draft: Draft, changes: DraftChanges, context: CallContext) -> Draft:
        return AgentService(self.storage).save_draft(draft, changes, context)

    def get_draft_agent(self, draft: Draft, context: CallContext) -> DraftAgent:
        factory = self._factory()
        return factory.get_draft_agent(draft, context)

    def get_session_agent(self, session_id: str, context: CallContext) -> SessionAgent:
        return self._factory().get_session_agent(session_id, context)

    def get_run(self, run_id: str, context: CallContext) -> RunView:
        return self._pending.get_run(self.storage, run_id, context)

    async def cancel(self, run_id: str, context: CallContext) -> bool:
        """仅在本次请求将执行转为 CANCELLED 时返回 True。"""
        return await self._pending.cancel(self.storage, run_id, context)

    def events(
        self, run_id: str, context: CallContext, *, after_sequence: int = 0
    ) -> AsyncIterator[RunEvent]:
        """从上次收到的序号之后回放并跟随，直到本次执行结束。"""
        return self._pending.events(self.storage, run_id, context, after_sequence)

    async def wait(self, run_id: str, context: CallContext) -> RunView:
        return await self._pending.wait(self.storage, run_id, context)

    def list_agents(self, context: CallContext) -> tuple[str, ...]:
        factory = self._factory()
        return factory.list_agents(context)

    def get_agent(self, agent_id: str, context: CallContext) -> Never:
        factory = self._factory()
        factory.get_agent(agent_id, context)

    def dispatch[Message, Result](
        self,
        host_context: Host,
        message: Message,
        handle: Callable[[CallContext, Message], Result],
    ) -> Result:
        return dispatch(self.identity_source, host_context, message, handle)


@overload
def start(
    storage: StorageBackend,
    *,
    sqlite_path: Path | None = None,
    require_persistent_audit: bool = False,
    retain_messages: bool = False,
    retain_native_history: bool = False,
    pending_capacity: int = 64,
    max_concurrency: int = 1,
    queue_timeout: float = 60.0,
    run_timeout: float = 300.0,
    provider_credentials: Mapping[str, str] | None = None,
    channel_key: bytes | None = None,
    channel_options: ChannelOptions | None = None,
) -> Application[object]: ...


@overload
def start[Host](
    storage: StorageBackend,
    *,
    sqlite_path: Path | None = None,
    require_persistent_audit: bool = False,
    retain_messages: bool = False,
    retain_native_history: bool = False,
    pending_capacity: int = 64,
    max_concurrency: int = 1,
    queue_timeout: float = 60.0,
    run_timeout: float = 300.0,
    provider_credentials: Mapping[str, str] | None = None,
    channel_key: bytes | None = None,
    channel_options: ChannelOptions | None = None,
    identity_source: IdentitySource[Host],
) -> Application[Host]: ...


def start[Host](
    storage: StorageBackend,
    *,
    sqlite_path: Path | None = None,
    require_persistent_audit: bool = False,
    retain_messages: bool = False,
    retain_native_history: bool = False,
    pending_capacity: int = 64,
    max_concurrency: int = 1,
    queue_timeout: float = 60.0,
    run_timeout: float = 300.0,
    provider_credentials: Mapping[str, str] | None = None,
    channel_key: bytes | None = None,
    channel_options: ChannelOptions | None = None,
    identity_source: IdentitySource[Host] | None = None,
) -> Application[Host]:
    pending = PendingRuns(
        capacity=pending_capacity,
        retain_messages=retain_messages,
        max_concurrency=max_concurrency,
        retain_native_history=retain_native_history,
        queue_timeout=queue_timeout,
        run_timeout=run_timeout,
    )
    backend: Storage
    if storage == StorageBackend.SQLITE:
        if sqlite_path is None:
            raise StorageUnavailable("存储后端 sqlite 需要指定 --sqlite-path")
        try:
            backend = SQLiteStorage(sqlite_path)
        except SQLiteInitializationError as error:
            raise StorageUnavailable(f"存储后端 sqlite 启动失败，{error}") from error
    elif storage == StorageBackend.MEMORY:
        if sqlite_path is not None:
            raise StorageUnavailable("存储后端 memory 不接受 --sqlite-path")
        backend = MemoryStorage()
    else:
        raise StorageUnavailable(f"存储后端 {storage} 尚未接入，无法启动")
    if require_persistent_audit and not backend.persistent_audit:
        backend.close()
        raise StorageUnavailable(f"存储后端 {storage} 不支持持久审计，无法启动")
    try:
        with backend.transaction() as tx:
            recover_interrupted_runs(tx)
    except Exception as error:
        backend.close()
        if isinstance(error, ExecutorUnconfirmed):
            raise StorageUnavailable(f"存储后端 {storage} 无法确认原执行者已失效") from error
        raise StorageUnavailable(f"存储后端 {storage} 恢复执行失败") from error
    runtimes = RuntimeRegistry()
    runtimes.register("simulated", SimulatedRuntime())
    for engine in ("codex", "claude"):
        runtimes.register(engine, SDKRuntime(engine, provider_credentials or {}))
    source = _UnconfiguredHost() if identity_source is None else identity_source
    handlers = HandlerRegistry()
    handlers.register(DEFAULT_APPLICATION_REVISION, Handler(prepare=str, verify=str))
    return Application(
        backend,
        runtimes,
        source,
        handlers,
        pending,
        require_persistent_audit,
        ChannelCredentials(channel_key),
        channel_options or ChannelOptions(),
    )
