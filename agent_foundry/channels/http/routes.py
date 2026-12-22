import hmac
import json
import secrets
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import APIKeyCookie

from agent_foundry.applications.audit import AuditQueryService
from agent_foundry.applications.debug import DebugService
from agent_foundry.applications.drafts import DraftManagement
from agent_foundry.applications.history import HistoryQueryService
from agent_foundry.applications.models import ModelManagement, ProviderRevision
from agent_foundry.channels.adapters import ChannelFailure, ChannelRegistry
from agent_foundry.channels.identity import (
    ChannelHost,
    ExternalIdentity,
    IdentityRejected,
    resolve_call_context,
)
from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS, Account
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind

from .passwords import verify_password
from .schemas import (
    AgentCatalog,
    AgentSummary,
    AuditEntry,
    AuditPage,
    AuditQuery,
    BindEmployee,
    BindTarget,
    BoundTarget,
    ChangeGrant,
    ChannelDirectory,
    ChannelOption,
    ChannelTypeInfo,
    CorrectEmployee,
    CreateAgent,
    CreatedAgent,
    CreateInstance,
    DebugCatalog,
    DebugRequest,
    DebugResponse,
    DraftKey,
    DraftOption,
    DraftResult,
    EmployeeAccess,
    EmployeeMapping,
    EngineOption,
    Error,
    EventPage,
    EventQuery,
    GrantDirectory,
    GrantQuery,
    HistoryCursor,
    HistoryEvent,
    HistoryMessage,
    HistoryPage,
    HistoryRun,
    HistoryUsage,
    InstanceCatalog,
    InstanceInfo,
    InstanceQuery,
    InstanceResult,
    InstanceTarget,
    Login,
    Logout,
    MappingList,
    MappingQuery,
    ModelCatalog,
    ModelInfo,
    ModelKey,
    ModelOption,
    ModelProbe,
    ModelResult,
    ProbeResult,
    RecentRun,
    RecentRuns,
    RunDetail,
    RunLookup,
    SaveDraft,
    SaveModel,
    SelectedMapping,
    Session,
    SessionDetail,
    SessionKey,
    SessionQuery,
    SessionSummary,
    SetInstanceEnabled,
    TargetEmployee,
    TargetReview,
    Traced,
    UpdateInstance,
)

WEB_CHANNEL = "web"
_COOKIE = "foundry_session"
_session_cookie = APIKeyCookie(name=_COOKIE, scheme_name="session", auto_error=False)


class AgentResult(Protocol):
    @property
    def agent_id(self) -> str: ...


class ChannelSummary(Protocol):
    @property
    def instance_id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def channel(self) -> str: ...

    @property
    def application_id(self) -> str: ...


class BotManager(Protocol):
    def options(self, context: CallContext) -> tuple[tuple[str, str, tuple[int, ...]], ...]: ...

    def bind(
        self,
        context: CallContext,
        bot_id: str,
        agent_id: str,
        version: int,
        *,
        require_instance: bool,
    ) -> None: ...


class GrantManager(Protocol):
    def can_read_own_history(self, context: CallContext) -> bool: ...

    def review_employee(
        self, context: CallContext, agent_id: str, employee: CallContext
    ) -> tuple[frozenset[AgentAction], bool]: ...

    def change_debug(
        self, context: CallContext, agent_id: str, employee: CallContext, *, enabled: bool
    ) -> None: ...

    def review_actions(
        self, context: CallContext, agent_id: str, employee: CallContext
    ) -> frozenset[AgentAction]: ...


class ChannelManager(Protocol):
    def get(self, context: CallContext, instance_id: str) -> ChannelSummary: ...

    def list(self, context: CallContext) -> tuple[ChannelSummary, ...]: ...

    def create(
        self,
        context: CallContext,
        *,
        name: str,
        channel: str,
        application_id: str,
        method: str,
        credentials: Mapping[str, str],
    ) -> ChannelSummary: ...

    def update(
        self,
        context: CallContext,
        instance_id: str,
        *,
        revision: int,
        name: str | None = None,
        method: str | None = None,
        enabled: bool | None = None,
        credentials: Mapping[str, str] | None = None,
    ) -> ChannelSummary: ...

    def test_connection(self, context: CallContext, instance_id: str) -> str | None: ...

    def reconnect(self, context: CallContext, instance_id: str) -> ChannelSummary: ...


class MappingManager(Protocol):
    def list(self, context: CallContext, instance_id: str) -> tuple[tuple[str, str], ...]: ...

    def bind(
        self, context: CallContext, instance_id: str, external_id: str, account: str
    ) -> None: ...

    def update_selected(
        self,
        context: CallContext,
        instance_id: str,
        matches: Callable[[str, str], bool],
        account: str | None,
    ) -> None: ...


class WebApplication(ChannelHost, Protocol):
    @property
    def audit(self) -> AuditQueryService: ...

    @property
    def debug(self) -> DebugService: ...

    @property
    def history_query(self) -> HistoryQueryService: ...

    @property
    def models(self) -> ModelManagement: ...

    @property
    def drafts(self) -> DraftManagement: ...

    @property
    def bots(self) -> BotManager: ...

    @property
    def grants(self) -> GrantManager: ...

    @property
    def mappings(self) -> MappingManager: ...

    @property
    def channels(self) -> ChannelManager: ...

    @property
    def adapters(self) -> ChannelRegistry: ...

    def create_agent(self, name: str, context: CallContext) -> AgentResult: ...


@dataclass
class WebState:
    host: WebApplication
    application_id: str
    dev_login: bool
    hashes: dict[Account, str] = field(repr=False)
    sessions: dict[str, Account] = field(default_factory=dict)

    _mapping_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)

    def session(self, account: Account | None, request_id: str) -> Session:
        return Session(
            account=account,
            accounts=DEVELOPMENT_ACCOUNTS if self.dev_login else (),
            request_id=request_id,
        )

    def mapping_id(self, instance_id: str, external_id: str, account: str) -> str:
        # 防止浏览器取得原始标识，实例或原员工变化后以前的选择也不再适用。
        row = json.dumps([instance_id, external_id, account]).encode()
        return hmac.digest(self._mapping_key, row, "sha256").hex()

    def identify(self, account: Account, request: Request) -> CallContext:
        identity = ExternalIdentity(WEB_CHANNEL, self.application_id, account.value)
        context = resolve_call_context(self.host.identity_source, identity)
        if (
            context.principal_kind != PrincipalKind.USER
            or context.principal_id not in DEVELOPMENT_ACCOUNTS
        ):
            raise IdentityRejected(context.request_id, "invalid_principal")
        request.state.context = context
        request.state.request_id = context.request_id
        return context


async def web_state(request: Request) -> WebState:
    state: WebState = request.app.state.web
    return state


Web = Annotated[WebState, Depends(web_state)]


async def current_user(
    request: Request, web: Web, token: Annotated[str | None, Depends(_session_cookie)]
) -> CallContext:
    account = web.sessions.get(token or "")
    if account is None:
        raise HTTPException(401)
    return web.identify(account, request)


CurrentUser = Annotated[CallContext, Depends(current_user)]

# 统一声明安全错误结构，参数校验失败与原接口一致返回 400。
router = APIRouter(
    prefix="/api",
    responses={"default": {"model": Error, "description": "可按请求 ID 追溯的安全错误"}},
)
_bad_request = {"model": Error, "description": "请求格式、字段或账号无效"}
_unauthorized = {"model": Error, "description": "未登录或身份无效"}
_forbidden = {"model": Error, "description": "权限不足或来源不受信任"}
_post_errors: dict[int | str, dict[str, object]] = {400: _bad_request, 403: _forbidden}


@router.get(
    "/session",
    operation_id="getSession",
    summary="获取当前身份和仅调试模式可选的账号",
    responses={401: _unauthorized},
)
async def get_session(request: Request, web: Web) -> Session:
    account = web.sessions.get(request.cookies.get(_COOKIE, ""))
    if account is not None:
        account = Account(web.identify(account, request).principal_id)
    return web.session(account, request.state.request_id)


@router.post(
    "/login",
    operation_id="login",
    summary="校验账号密码或在调试模式选择账号，成功后替换旧会话",
    responses={**_post_errors, 401: {"model": Error, "description": "登录失败或身份无效"}},
)
async def login(body: Login, request: Request, response: Response, web: Web) -> Session:
    if not web.dev_login and not await run_in_threadpool(
        verify_password, web.hashes.get(body.account), body.password
    ):
        raise HTTPException(401)
    context = web.identify(body.account, request)
    web.sessions.pop(request.cookies.get(_COOKIE, ""), None)
    token = secrets.token_urlsafe(32)
    web.sessions[token] = body.account
    response.set_cookie(_COOKIE, token, httponly=True, samesite="strict")
    return web.session(Account(context.principal_id), context.request_id)


@router.post("/logout", operation_id="logout", summary="注销当前会话", responses=_post_errors)
async def logout(body: Logout, request: Request, response: Response, web: Web) -> Session:
    web.sessions.pop(request.cookies.get(_COOKIE, ""), None)
    response.delete_cookie(_COOKIE, httponly=True, samesite="strict")
    return web.session(None, request.state.request_id)


@router.post(
    "/agents",
    operation_id="createAgent",
    summary="由当前账号创建 Agent，需 agent.create 权限",
    responses={
        **_post_errors,
        401: _unauthorized,
        500: {"model": Error, "description": "服务暂时不可用"},
    },
)
def create_agent(body: CreateAgent, web: Web, context: CurrentUser) -> CreatedAgent:
    draft = web.host.create_agent(body.name, context)
    return CreatedAgent(agent_id=draft.agent_id, request_id=context.request_id)


@contextmanager
def _management_operation() -> Iterator[None]:
    try:
        yield
    except LookupError:
        raise HTTPException(404) from None
    except ValueError:
        raise HTTPException(409) from None


_mapping_errors: dict[int | str, dict[str, object]] = {
    **_post_errors,
    401: _unauthorized,
    404: {"model": Error, "description": "当前范围内无此实例"},
    409: {"model": Error, "description": "映射冲突或记录已变更"},
    500: {"model": Error, "description": "服务暂时不可用"},
}


@router.get(
    "/channels",
    operation_id="listChannels",
    summary="超级管理员查看当前范围内的渠道实例及员工",
    responses={401: _unauthorized, 403: _forbidden, 500: _mapping_errors[500]},
)
def list_channels(web: Web, context: CurrentUser) -> ChannelDirectory:
    instances = web.host.channels.list(context)
    return ChannelDirectory(
        scope=context.scope,
        accounts=DEVELOPMENT_ACCOUNTS,
        request_id=context.request_id,
        instances=tuple(
            ChannelOption(
                instance_id=item.instance_id,
                name=item.name,
                channel=item.channel,
                application_id=item.application_id,
            )
            for item in instances
        ),
    )


def _external_hint(external_id: str) -> str:
    return f"{external_id[:3]}…{external_id[-4:]}" if len(external_id) > 8 else "••••"


@router.post(
    "/channel-mappings/list",
    operation_id="listMappings",
    summary="超级管理员查看该实例的脱敏员工映射",
    responses=_mapping_errors,
)
def list_mappings(body: MappingQuery, web: Web, context: CurrentUser) -> MappingList:
    with _management_operation():
        rows = web.host.mappings.list(context, body.instance_id)
    return MappingList(
        request_id=context.request_id,
        mappings=tuple(
            EmployeeMapping(
                mapping_id=web.mapping_id(body.instance_id, external_id, account),
                external_id_hint=_external_hint(external_id),
                account=Account(account),
            )
            for external_id, account in rows
        ),
    )


@router.post(
    "/channel-mappings/bind",
    operation_id="bindEmployee",
    summary="超级管理员登记已核实的外部身份",
    responses=_mapping_errors,
)
def bind_employee(body: BindEmployee, web: Web, context: CurrentUser) -> Traced:
    with _management_operation():
        web.host.mappings.bind(context, body.instance_id, body.external_id, body.account.value)
    return Traced(request_id=context.request_id)


def _selected(body: SelectedMapping, web: WebState) -> Callable[[str, str], bool]:
    def matches(external_id: str, account: str) -> bool:
        return hmac.compare_digest(
            body.mapping_id, web.mapping_id(body.instance_id, external_id, account)
        )

    return matches


@router.post(
    "/channel-mappings/change",
    operation_id="correctEmployee",
    summary="超级管理员更正选中映射的员工",
    responses=_mapping_errors,
)
def correct_employee(body: CorrectEmployee, web: Web, context: CurrentUser) -> Traced:
    with _management_operation():
        web.host.mappings.update_selected(
            context, body.instance_id, _selected(body, web), body.account.value
        )
    return Traced(request_id=context.request_id)


@router.post(
    "/channel-mappings/unbind",
    operation_id="unbindEmployee",
    summary="超级管理员解除选中的员工映射",
    responses=_mapping_errors,
)
def unbind_employee(body: SelectedMapping, web: Web, context: CurrentUser) -> Traced:
    with _management_operation():
        web.host.mappings.update_selected(context, body.instance_id, _selected(body, web), None)
    return Traced(request_id=context.request_id)


_instance_errors: dict[int | str, dict[str, object]] = {
    **_mapping_errors,
    404: {"model": Error, "description": "找不到当前范围的实例或启用所需的目标"},
    409: {"model": Error, "description": "配置无效、应用重复或实例状态已改变"},
}


@router.get(
    "/channel-instances",
    operation_id="listChannelInstances",
    summary="管理员读取已注册的类型声明、当前范围的实例详情和实时状态",
    responses={401: _unauthorized, 403: _forbidden, 500: _instance_errors[500]},
)
def list_instances(web: Web, context: CurrentUser) -> InstanceCatalog:
    instances = web.host.channels.list(context)
    return InstanceCatalog(
        request_id=context.request_id,
        types=tuple(
            ChannelTypeInfo.model_validate(spec, from_attributes=True)
            for spec in web.host.adapters.types()
        ),
        instances=tuple(
            InstanceInfo.model_validate(item, from_attributes=True) for item in instances
        ),
    )


def _instance_result(context: CallContext, item: ChannelSummary) -> InstanceResult:
    return InstanceResult(
        request_id=context.request_id,
        instance=InstanceInfo.model_validate(item, from_attributes=True),
    )


@router.post(
    "/channel-instances/create",
    operation_id="createChannelInstance",
    summary="新增停用的渠道实例，不测试或启动连接",
    responses=_instance_errors,
)
def create_instance(body: CreateInstance, web: Web, context: CurrentUser) -> InstanceResult:
    with _management_operation():
        item = web.host.channels.create(
            context,
            name=body.name,
            channel=body.channel,
            application_id=body.application_id,
            method=body.method,
            credentials={k: v.get_secret_value() for k, v in body.credentials.items()},
        )
    return _instance_result(context, item)


@router.post(
    "/channel-instances/update",
    operation_id="updateChannelInstance",
    summary="按配置修订更新名称、接入方式或凭据",
    responses=_instance_errors,
)
def update_instance(body: UpdateInstance, web: Web, context: CurrentUser) -> InstanceResult:
    with _management_operation():
        item = web.host.channels.update(
            context,
            body.instance_id,
            revision=body.revision,
            name=body.name,
            method=body.method,
            credentials={k: v.get_secret_value() for k, v in body.credentials.items()},
        )
    return _instance_result(context, item)


@router.post(
    "/channel-instances/enable",
    operation_id="setChannelInstanceEnabled",
    summary="按配置修订启用或停用实例，启用前须绑定目标",
    responses=_instance_errors,
)
def enable_instance(body: SetInstanceEnabled, web: Web, context: CurrentUser) -> InstanceResult:
    with _management_operation():
        item = web.host.channels.update(
            context, body.instance_id, revision=body.revision, enabled=body.enabled
        )
    return _instance_result(context, item)


@router.post(
    "/channel-instances/test",
    operation_id="testChannelConnection",
    summary="测试已保存的凭据和连接，返回脱敏失败分类，不订阅事件",
    responses=_instance_errors,
)
def test_instance(body: InstanceQuery, web: Web, context: CurrentUser) -> ProbeResult:
    with _management_operation():
        failure = web.host.channels.test_connection(context, body.instance_id)
    return ProbeResult(
        request_id=context.request_id, failure=ChannelFailure(failure) if failure else None
    )


@router.post(
    "/channel-instances/reconnect",
    operation_id="reconnectChannelInstance",
    summary="仅重连指定的已启用实例",
    responses=_instance_errors,
)
def reconnect_instance(body: InstanceQuery, web: Web, context: CurrentUser) -> InstanceResult:
    with _management_operation():
        item = web.host.channels.reconnect(context, body.instance_id)
    return _instance_result(context, item)


_target_errors: dict[int | str, dict[str, object]] = {
    **_instance_errors,
    404: {"model": Error, "description": "当前范围内未找到实例或草稿修订"},
    409: {"model": Error, "description": "目标不可用或修订无效"},
}


@router.post(
    "/channel-instances/target",
    operation_id="reviewChannelTarget",
    summary="管理员查看当前实例的绑定、可选草稿和映射员工的有效权限",
    responses=_target_errors,
)
def review_target(body: InstanceQuery, web: Web, context: CurrentUser) -> TargetReview:
    with _management_operation():
        instance = web.host.channels.get(context, body.instance_id)
        target = InstanceInfo.model_validate(instance, from_attributes=True).target
        options = web.host.bots.options(context)
        employees = []
        for external_id, account in web.host.mappings.list(context, body.instance_id):
            actions = None
            if target is not None:
                identity = ExternalIdentity(instance.channel, instance.application_id, external_id)
                try:
                    employee = resolve_call_context(web.host.identity_source, identity)
                except IdentityRejected:
                    raise ValueError("员工映射已失效") from None
                if employee.principal_id != account:
                    raise ValueError("员工映射已更改")
                actions = web.host.grants.review_actions(context, target.agent_id, employee)
            employees.append(
                TargetEmployee(
                    external_id_hint=_external_hint(external_id),
                    account=Account(account),
                    can_debug=AgentAction.DEBUG in actions if actions is not None else None,
                    can_read_own_history=AgentAction.READ_OWN_HISTORY in actions
                    if actions is not None
                    else None,
                )
            )
    return TargetReview(
        request_id=context.request_id,
        scope=context.scope,
        instance_id=instance.instance_id,
        target=target,
        agents=tuple(
            DraftOption(agent_id=key, name=name, versions=versions)
            for key, name, versions in options
        ),
        employees=tuple(employees),
    )


@router.post(
    "/channel-instances/bind-target",
    operation_id="bindChannelTarget",
    summary="管理员将已保存的实例绑定到指定的 Agent 草稿修订，不改变授权",
    responses=_target_errors,
)
def bind_target(body: BindTarget, web: Web, context: CurrentUser) -> BoundTarget:
    with _management_operation():
        web.host.bots.bind(
            context, body.instance_id, body.agent_id, body.version, require_instance=True
        )
    return BoundTarget(
        request_id=context.request_id,
        instance_id=body.instance_id,
        target=InstanceTarget(agent_id=body.agent_id, version=body.version),
    )


_management_errors: dict[int | str, dict[str, object]] = {
    **_instance_errors,
    404: {"model": Error, "description": "当前范围内未找到该版本"},
    409: {"model": Error, "description": "配置无效或版本已变化"},
}


@router.get(
    "/models",
    operation_id="listModels",
    summary="管理员查看模型服务及修订",
    responses={401: _unauthorized, 403: _forbidden, 500: _management_errors[500]},
)
def list_models(web: Web, context: CurrentUser) -> ModelCatalog:
    return ModelCatalog(
        request_id=context.request_id,
        models=tuple(
            ModelOption(
                resource_id=item.resource_id,
                revision=item.revision,
                name=item.name,
                enabled=item.enabled,
                protocol=item.config.protocol,
                model=item.config.model,
            )
            for item in web.host.models.list(context)
        ),
    )


def _model_result(context: CallContext, item: ProviderRevision) -> ModelResult:
    return ModelResult(
        request_id=context.request_id,
        service=ModelInfo(
            resource_id=item.resource_id,
            revision=item.revision,
            name=item.name,
            enabled=item.enabled,
            protocol=item.config.protocol,
            model=item.config.model,
            endpoint=item.config.endpoint,
            credential_ref=item.config.credential_ref,
        ),
    )


@router.post(
    "/models/detail",
    operation_id="getModel",
    summary="管理员读取指定模型服务修订",
    responses=_management_errors,
)
def get_model(body: ModelKey, web: Web, context: CurrentUser) -> ModelResult:
    with _management_operation():
        item = web.host.models.get(context, body.resource_id, body.revision)
    return _model_result(context, item)


@router.post(
    "/models/save",
    operation_id="saveModel",
    summary="新增模型服务或基于当前修订保存新版本，不发起连接",
    responses=_management_errors,
)
def save_model(body: SaveModel, web: Web, context: CurrentUser) -> ModelResult:
    with _management_operation():
        item = web.host.models.save_revision(
            context,
            base=(body.base.resource_id, body.base.revision) if body.base else None,
            name=body.name,
            protocol=body.protocol,
            model=body.model,
            endpoint=body.endpoint,
            credential_ref=body.credential_ref,
        )
    return _model_result(context, item)


@router.get(
    "/agents",
    operation_id="listDraftAgents",
    summary="查看有编辑权的 Agent 和草稿版本",
    responses={401: _unauthorized, 403: _forbidden, 500: _management_errors[500]},
)
def list_draft_agents(web: Web, context: CurrentUser) -> AgentCatalog:
    return AgentCatalog(
        request_id=context.request_id,
        agents=tuple(
            AgentSummary(agent_id=key, name=name, versions=versions)
            for key, name, versions in web.host.drafts.list(context)
        ),
    )


@router.post(
    "/agents/draft",
    operation_id="getDraft",
    summary="读取有编辑权的指定草稿版本",
    responses=_management_errors,
)
def get_draft(body: DraftKey, web: Web, context: CurrentUser) -> DraftResult:
    with _management_operation():
        overview = web.host.drafts.get(context, body.agent_id, body.version)
    draft = overview.draft
    binding = draft.resources[0] if len(draft.resources) == 1 else None
    return DraftResult(
        request_id=context.request_id,
        agent=AgentSummary(agent_id=draft.agent_id, name=overview.name, versions=overview.versions),
        binding=ModelKey(resource_id=binding[0], revision=binding[1]) if binding else None,
        models=tuple(ModelOption.model_validate(m, from_attributes=True) for m in overview.models),
        version=draft.version,
        instructions=draft.instructions,
        engine=draft.engine,
        engines=tuple(
            EngineOption(name=engine, protocols=protocols)
            for engine, protocols in web.host.drafts.engines().items()
        ),
    )


@router.post(
    "/agents/save",
    operation_id="saveDraft",
    summary="基于指定草稿保存新版本，允许配置不完整",
    responses=_management_errors,
)
def save_draft(body: SaveDraft, web: Web, context: CurrentUser) -> DraftResult:
    with _management_operation():
        draft = web.host.drafts.save(
            context,
            body.agent_id,
            body.version,
            body.instructions,
            body.engine,
            (body.binding.resource_id, body.binding.revision) if body.binding else None,
            replace_binding="binding" in body.model_fields_set,
        )
    return get_draft(DraftKey(agent_id=draft.agent_id, version=draft.version), web, context)


def _employee(web: Web, account: str) -> CallContext:
    try:
        employee = resolve_call_context(
            web.host.identity_source, ExternalIdentity(WEB_CHANNEL, web.application_id, account)
        )
    except IdentityRejected:
        raise LookupError("员工不可用") from None
    if employee.principal_id != account:
        raise LookupError("账号映射不匹配")
    return employee


@router.post(
    "/agents/grants",
    operation_id="reviewAgentGrants",
    summary="管理员核对指定 Agent 的员工调试与本人历史权限",
    responses=_management_errors,
)
def review_agent_grants(body: GrantQuery, web: Web, context: CurrentUser) -> GrantDirectory:
    with _management_operation():
        rows = []
        for account in ("tester", "user"):
            actions, granted = web.host.grants.review_employee(
                context, body.agent_id, _employee(web, account)
            )
            rows.append(
                EmployeeAccess(
                    account=account,
                    can_debug=AgentAction.DEBUG in actions,
                    can_read_own_history=AgentAction.READ_OWN_HISTORY in actions,
                    granted=granted,
                )
            )
    return GrantDirectory(
        request_id=context.request_id,
        agent_id=body.agent_id,
        scope=context.scope,
        employees=tuple(rows),
    )


def _change_debug(
    body: ChangeGrant, web: Web, context: CurrentUser, enabled: bool
) -> GrantDirectory:
    with _management_operation():
        web.host.grants.change_debug(
            context, body.agent_id, _employee(web, body.account), enabled=enabled
        )
    return review_agent_grants(GrantQuery(agent_id=body.agent_id), web, context)


@router.post(
    "/agents/grant",
    operation_id="grantAgentDebug",
    summary="管理员授予指定员工调试和本人历史读取权",
    responses=_management_errors,
)
def grant_agent_debug(body: ChangeGrant, web: Web, context: CurrentUser) -> GrantDirectory:
    return _change_debug(body, web, context, True)


@router.post(
    "/agents/revoke",
    operation_id="revokeAgentDebug",
    summary="管理员撤销指定员工的 Agent 调试授权，保留岗位权限",
    responses=_management_errors,
)
def revoke_agent_debug(body: ChangeGrant, web: Web, context: CurrentUser) -> GrantDirectory:
    return _change_debug(body, web, context, False)


@router.get(
    "/agents/debuggable",
    operation_id="listDebuggableAgents",
    summary="列出当前员工可试调的 Agent 及本人历史入口权限",
    responses={401: _unauthorized, 403: _forbidden, 500: _management_errors[500]},
)
def list_debuggable_agents(web: Web, context: CurrentUser) -> DebugCatalog:
    return DebugCatalog(
        can_read_history=web.host.grants.can_read_own_history(context),
        request_id=context.request_id,
        agents=tuple(
            AgentSummary(agent_id=key, name=name, versions=versions)
            for key, name, versions in web.host.drafts.debuggable(context)
        ),
    )


@router.post(
    "/agents/debug",
    operation_id="debugDraft",
    summary="以当前员工身份在独立会话试调指定版本并等待终态",
    responses={
        **_management_errors,
        409: {"model": Error, "description": "试调未完成，返回脱敏原因"},
    },
)
async def debug_draft(
    body: DebugRequest, web: Web, context: CurrentUser, request: Request
) -> DebugResponse:
    debug = web.host.debug
    submitted = await debug.submit(
        context, body.agent_id, body.version, body.message, require_reply=True
    )
    result = await debug.wait(context, submitted.run_id)
    if web.sessions.get(request.cookies.get(_COOKIE, "")) is None:
        raise HTTPException(401)
    if result.status in ("PENDING", "RUNNING"):
        raise RuntimeError("试调未提交终态")
    return DebugResponse(
        request_id=result.request_id,
        session_id=result.session_id,
        run_id=result.run_id,
        status=result.status,
        reply=result.reply if result.status == "COMPLETED" else None,
        reason={
            "FAILED": "执行失败，请凭请求 ID 联系管理员。",
            "CANCELLED": "执行已取消。",
            "TIMEOUT": "执行超时。",
        }.get(result.status),
    )


@router.post(
    "/models/test",
    operation_id="testModelRevision",
    summary="管理员主动测试已保存的指定模型版本，返回脱敏结果",
    responses={**_post_errors, 401: _unauthorized, 500: _management_errors[500]},
)
async def test_model_revision(body: ModelKey, web: Web, context: CurrentUser) -> ModelProbe:
    result = await web.host.models.test(context, body.resource_id, body.revision)
    return ModelProbe.model_validate(result, from_attributes=True)


@router.post(
    "/audit/query",
    operation_id="queryAudit",
    summary="按请求 ID 查询当前范围的审计日志，按记录顺序倒序返回，每页 20 条",
    responses={
        **_post_errors,
        401: _unauthorized,
        404: {"model": Error, "description": "分页位置无效，请重新查询"},
        500: _management_errors[500],
    },
)
def query_audit(body: AuditQuery, web: Web, context: CurrentUser) -> AuditPage:
    try:
        page = web.host.audit.query(context, request_id=body.request_id, before=body.before)
    except LookupError:
        raise HTTPException(404) from None
    return AuditPage(
        request_id=context.request_id,
        records=tuple(
            AuditEntry.model_validate(event, from_attributes=True) for event in page.records
        ),
        next_before=page.next_before,
    )


_history_errors: dict[int | str, dict[str, object]] = {
    **_post_errors,
    401: _unauthorized,
    500: _management_errors[500],
}


@router.get(
    "/history/recent",
    operation_id="listRecentRuns",
    summary="按提交倒序列出本人获准的最近 5 次执行，不含消息正文",
    responses={401: _unauthorized, 403: _forbidden, 500: _management_errors[500]},
)
def recent_runs(web: Web, context: CurrentUser) -> RecentRuns:
    return RecentRuns(
        request_id=context.request_id,
        runs=tuple(
            RecentRun(
                run_id=item.run.run_id,
                session_id=item.run.session_id,
                agent_id=item.agent_id,
                version=item.version,
                model=item.run.model,
                status=item.run.status,
                queued_at=item.run.queued_at,
            )
            for item in web.host.history_query.recent(context)
        ),
    )


@router.post(
    "/history/sessions",
    operation_id="listHistorySessions",
    summary="按最近提交倒序分页查询本人获准的会话，每页 20 条",
    responses=_history_errors,
)
def history_sessions(body: SessionQuery, web: Web, context: CurrentUser) -> HistoryPage:
    cursor = body.cursor
    if cursor and cursor.before > cursor.snapshot:
        raise HTTPException(400)
    page = web.host.history_query.sessions(
        context, (cursor.snapshot, cursor.before) if cursor else None
    )
    return HistoryPage(
        request_id=context.request_id,
        sessions=tuple(
            SessionSummary.model_validate(item, from_attributes=True) for item in page.sessions
        ),
        next_cursor=HistoryCursor.model_validate(page.next_cursor, from_attributes=True)
        if page.next_cursor
        else None,
    )


@router.post(
    "/history/detail",
    operation_id="getSessionDetail",
    summary="查询获准会话的执行和消息，按序号每页读取 20 条消息",
    responses=_history_errors,
)
def session_detail(body: SessionKey, web: Web, context: CurrentUser) -> SessionDetail:
    detail = web.host.history_query.detail(
        context, body.session_id, body.after_sequence, include_messages=body.include_messages
    )
    session = detail.runs[0]
    return SessionDetail(
        request_id=context.request_id,
        session_id=body.session_id,
        agent_id=session.agent_id,
        version=session.version,
        messages=tuple(
            HistoryMessage.model_validate(item, from_attributes=True) for item in detail.messages
        ),
        next_after=detail.next_after,
        runs=tuple(
            HistoryRun.model_validate(record.run, from_attributes=True) for record in detail.runs
        ),
    )


@router.post(
    "/history/lookup",
    operation_id="getRunByRequest",
    summary="按原请求 ID 查询获准执行、失败环节、脱敏原因码和用量",
    responses={
        **_history_errors,
        403: {"model": Error, "description": "无权访问、未找到唯一执行或来源不受信任"},
    },
)
def run_by_request(body: RunLookup, web: Web, context: CurrentUser) -> RunDetail:
    query = web.host.history_query
    record = query.run_by_request(context, body.request_id)
    return RunDetail(
        request_id=context.request_id,
        session_id=record.run.session_id,
        agent_id=record.agent_id,
        version=record.version,
        run=HistoryRun.model_validate(record.run, from_attributes=True),
        failure_stage=record.failure_stage,
        error_code=record.run.error_code,
        usage=tuple(
            HistoryUsage.model_validate(item, from_attributes=True)
            for item in query.usage(context, record.run.run_id)
        )
        if record.run.ended_at is not None
        else (),
    )


@router.post(
    "/history/events",
    operation_id="listRunEvents",
    summary="按序号分页查询获准执行的事件，每页 50 条，不含流式正文",
    responses=_history_errors,
)
def run_events(body: EventQuery, web: Web, context: CurrentUser) -> EventPage:
    events, next_after = web.host.history_query.events(context, body.run_id, body.after_sequence)
    return EventPage(
        request_id=context.request_id,
        events=tuple(HistoryEvent.model_validate(item, from_attributes=True) for item in events),
        next_after=next_after,
    )


def build_api() -> FastAPI:
    """注册契约不依赖运行中的应用、数据库或前端构建产物。"""
    api = FastAPI(
        title="AgentFoundry 开发后台",
        version="0.1.0",
        description="仅供本机开发与验收。每次请求生成独立 request_id，服务端按当前会话鉴权。",
    )
    api.include_router(router)
    return api
