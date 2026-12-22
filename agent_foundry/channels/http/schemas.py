from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from agent_foundry.channels.adapters import ChannelFailure, ChannelStatus
from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS, Account


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Payload):
    account: Account
    password: SecretStr | None = Field(
        default=None, max_length=1024, description="普通模式必填，调试选账号时省略"
    )


class Logout(Payload):
    """退出登录只接受空对象。"""


class CreateAgent(Payload):
    name: Annotated[str, Field(pattern=r"\S")]


class Traced(Payload):
    request_id: Annotated[str, Field(pattern="^[0-9a-f]{32}$")]


class Session(Traced):
    account: Account | None
    accounts: Annotated[
        tuple[Account, ...],
        Field(
            description="仅调试登录时提供可选账号，普通模式为空",
            max_length=len(DEVELOPMENT_ACCOUNTS),
            json_schema_extra={"uniqueItems": True},
        ),
    ]


class CreatedAgent(Traced):
    agent_id: Annotated[str, Field(min_length=1)]


class Error(Traced):
    error: Annotated[str, Field(min_length=1)]


class ChannelOption(Payload):
    instance_id: str
    name: str
    channel: str
    application_id: str


class ChannelDirectory(Traced):
    scope: str
    accounts: tuple[Account, ...]
    instances: tuple[ChannelOption, ...]


class MappingQuery(Payload):
    instance_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]+$")]


class BindEmployee(MappingQuery):
    external_id: Annotated[str, Field(pattern=r"^\S+$", description="核实后的飞书 open_id")]
    account: Account


class SelectedMapping(MappingQuery):
    mapping_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class CorrectEmployee(SelectedMapping):
    account: Account


class EmployeeMapping(Payload):
    mapping_id: str
    external_id_hint: str
    account: Account


class MappingList(Traced):
    mappings: tuple[EmployeeMapping, ...]


class ChannelField(Payload):
    name: str
    label: str
    sensitive: bool


class ChannelTypeInfo(Payload):
    channel: str
    methods: tuple[str, ...]
    fields: tuple[ChannelField, ...]


class InstanceTarget(Payload):
    agent_id: str
    version: int


class InstanceInfo(ChannelOption):
    method: str
    revision: int
    enabled: bool
    mode: Literal["draft"] = "draft"
    target: InstanceTarget | None
    credential_configured: bool
    status: ChannelStatus
    failure: ChannelFailure | None


class InstanceCatalog(Traced):
    types: tuple[ChannelTypeInfo, ...]
    instances: tuple[InstanceInfo, ...]


class InstanceResult(Traced):
    instance: InstanceInfo


class ProbeResult(Traced):
    failure: ChannelFailure | None


class InstanceQuery(Payload):
    instance_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]+$")]


class CreateInstance(Payload):
    channel: str
    application_id: str
    name: str
    method: str
    credentials: dict[str, SecretStr] = Field(json_schema_extra={"writeOnly": True})


class UpdateInstance(InstanceQuery):
    revision: Annotated[int, Field(strict=True, ge=1)]
    name: str
    method: str
    credentials: dict[str, SecretStr] = Field(
        default_factory=dict,
        description="仅发送替换值，空字符串保留原值",
        json_schema_extra={"writeOnly": True},
    )


class SetInstanceEnabled(InstanceQuery):
    revision: Annotated[int, Field(strict=True, ge=1)]
    enabled: StrictBool


class DraftOption(Payload):
    agent_id: str
    name: str
    versions: tuple[int, ...]


class TargetEmployee(Payload):
    external_id_hint: str
    account: Account
    can_debug: bool | None
    can_read_own_history: bool | None


class TargetReview(Traced):
    instance_id: str
    scope: str
    target: InstanceTarget | None
    agents: tuple[DraftOption, ...]
    employees: tuple[TargetEmployee, ...]


class BindTarget(InstanceQuery):
    agent_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]+$")]
    version: Annotated[int, Field(strict=True, ge=1, lt=2**63)]


class BoundTarget(Traced):
    instance_id: str
    target: InstanceTarget


ResourceId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]+$")]
Revision = Annotated[int, Field(strict=True, ge=1, lt=2**63)]


class ModelKey(Payload):
    resource_id: ResourceId
    revision: Revision


class ModelOption(ModelKey):
    name: str
    protocol: str
    model: str
    enabled: bool


class ModelInfo(ModelOption):
    endpoint: str
    credential_ref: str


class ModelCatalog(Traced):
    models: tuple[ModelOption, ...]


class ModelResult(Traced):
    service: ModelInfo


class SaveModel(Payload):
    name: str
    protocol: Literal["responses", "anthropic_messages", "simulated"]
    model: str
    endpoint: str
    credential_ref: Annotated[str, Field(pattern=r"^env:[A-Za-z_][A-Za-z0-9_]*$")]
    base: ModelKey | None = None


class DraftKey(Payload):
    agent_id: ResourceId
    version: Revision


class AgentSummary(Payload):
    agent_id: str
    name: str
    versions: tuple[int, ...]


class AgentCatalog(Traced):
    agents: tuple[AgentSummary, ...]


class EngineOption(Payload):
    name: str
    protocols: tuple[str, ...]


class DraftResult(Traced):
    agent: AgentSummary
    version: int
    instructions: str | None
    engine: str | None
    engines: tuple[EngineOption, ...]
    binding: ModelKey | None
    models: tuple[ModelOption, ...]


class SaveDraft(DraftKey):
    instructions: str | None
    engine: str | None
    binding: ModelKey | None = None


class GrantQuery(Payload):
    agent_id: ResourceId


class ChangeGrant(GrantQuery):
    account: Literal["tester", "user"]


class EmployeeAccess(Payload):
    account: Literal["tester", "user"]
    can_debug: bool
    can_read_own_history: bool
    granted: bool


class GrantDirectory(Traced):
    agent_id: str
    scope: str
    employees: tuple[EmployeeAccess, ...]


class DebugRequest(DraftKey):
    message: Annotated[str, Field(pattern=r"\S", repr=False)]


class DebugResponse(Traced):
    session_id: str
    run_id: str
    status: Literal["COMPLETED", "FAILED", "TIMEOUT", "CANCELLED"]
    reply: str | None = Field(repr=False)
    reason: str | None


class ModelProbe(Traced):
    resource_id: ResourceId
    revision: Revision
    success: bool
    reason: (
        Literal["model_unavailable", "engine_failure", "run_timeout", "not_found", "invalid_config"]
        | None
    )


class AuditQuery(Payload):
    request_id: ResourceId | None = None
    before: ResourceId | None = None


class AuditEntry(Payload):
    audit_id: str
    occurred_at: datetime
    request_id: str
    principal_kind: Literal["user", "service"]
    principal_id: str
    scope: str
    target_id: str
    action: str
    decision: Literal["allow", "deny"] | None
    result: Literal["success", "failure", "unknown"] | None
    reason_code: str | None
    session_id: str | None
    run_id: str | None


class AuditPage(Traced):
    records: tuple[AuditEntry, ...]
    next_before: str | None


class DebugCatalog(AgentCatalog):
    can_read_history: bool


class HistoryCursor(Payload):
    snapshot: Revision
    before: Revision


class SessionQuery(Payload):
    cursor: HistoryCursor | None = None


class SessionSummary(Payload):
    session_id: str
    agent_id: str
    version: int
    created_at: datetime


class HistoryPage(Traced):
    sessions: tuple[SessionSummary, ...]
    next_cursor: HistoryCursor | None


class SessionKey(Payload):
    session_id: ResourceId
    include_messages: StrictBool = Field(default=True, description="仅核对执行时可关闭正文读取")
    after_sequence: Annotated[int, Field(strict=True, ge=0, lt=2**63)] = 0


class HistoryMessage(Payload):
    sequence: int
    run_id: str
    role: Literal["user", "assistant"]
    body: str = Field(repr=False)
    created_at: datetime


HistoryStatus = Literal["PENDING", "RUNNING", "COMPLETED", "FAILED", "TIMEOUT", "CANCELLED"]


class HistoryRun(Payload):
    run_id: str
    request_id: str
    engine: str
    model: str
    status: HistoryStatus
    queued_at: datetime


class RunLookup(Payload):
    request_id: ResourceId


class HistoryCost(Payload):
    amount: Decimal
    currency: str


class UsageStats(Payload):
    input_tokens: int | None
    output_tokens: int | None
    call_count: int | None
    cost: HistoryCost | None


class HistoryUsage(Payload):
    granularity: Literal["call", "turn"]
    source: Literal["provider_response", "runtime"]
    provider: str | None
    model: str | None
    usage: UsageStats | None


class RunDetail(Traced):
    session_id: str
    agent_id: str
    version: int
    run: HistoryRun
    failure_stage: (
        Literal["queue", "authorization", "storage", "engine", "verification", "execution"] | None
    )
    error_code: str | None
    usage: tuple[HistoryUsage, ...] = Field(description="已记录的用量，空列表或空值表示未知")


class RecentRun(Payload):
    run_id: str
    session_id: str
    agent_id: str
    version: int
    model: str
    status: HistoryStatus
    queued_at: datetime


class RecentRuns(Traced):
    runs: tuple[RecentRun, ...] = Field(max_length=5)


class SessionDetail(Traced):
    session_id: str
    agent_id: str
    version: int
    messages: tuple[HistoryMessage, ...]
    next_after: int | None
    runs: tuple[HistoryRun, ...]


class EventQuery(Payload):
    run_id: ResourceId
    after_sequence: Annotated[int, Field(strict=True, ge=0, lt=2**63)] = 0


class HistoryEvent(Payload):
    sequence: int
    kind: Literal["PENDING", "RUNNING", "DELTA", "COMPLETED", "FAILED", "TIMEOUT", "CANCELLED"]
    occurred_at: datetime


class EventPage(Traced):
    events: tuple[HistoryEvent, ...]
    next_after: int | None
