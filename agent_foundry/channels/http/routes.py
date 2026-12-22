import secrets
from dataclasses import dataclass, field
from typing import Annotated, Protocol

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.security import APIKeyCookie

from agent_foundry.channels.identity import (
    ChannelHost,
    ExternalIdentity,
    IdentityRejected,
    resolve_call_context,
)
from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS, Account
from agent_foundry.framework.authorization import CallContext, PrincipalKind

from .schemas import CreateAgent, CreatedAgent, Error, Login, Logout, Session

WEB_CHANNEL = "web"
_COOKIE = "foundry_session"
_session_cookie = APIKeyCookie(name=_COOKIE, scheme_name="session", auto_error=False)


class AgentResult(Protocol):
    @property
    def agent_id(self) -> str: ...


class WebApplication(ChannelHost, Protocol):
    def create_agent(self, name: str, context: CallContext) -> AgentResult: ...


@dataclass
class WebState:
    host: WebApplication
    application_id: str
    sessions: dict[str, Account] = field(default_factory=dict)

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
    summary="获取当前账号及可选的开发账号",
    responses={401: _unauthorized},
)
async def get_session(request: Request, web: Web) -> Session:
    account = web.sessions.get(request.cookies.get(_COOKIE, ""))
    if account is not None:
        account = Account(web.identify(account, request).principal_id)
    return Session(
        account=account, accounts=DEVELOPMENT_ACCOUNTS, request_id=request.state.request_id
    )


@router.post(
    "/login",
    operation_id="login",
    summary="选择开发账号并替换旧会话",
    responses={**_post_errors, 401: _unauthorized},
)
async def login(body: Login, request: Request, response: Response, web: Web) -> Session:
    context = web.identify(body.account, request)
    web.sessions.pop(request.cookies.get(_COOKIE, ""), None)
    token = secrets.token_urlsafe(32)
    web.sessions[token] = body.account
    response.set_cookie(_COOKIE, token, httponly=True, samesite="strict")
    return Session(
        account=Account(context.principal_id),
        accounts=DEVELOPMENT_ACCOUNTS,
        request_id=context.request_id,
    )


@router.post("/logout", operation_id="logout", summary="注销当前会话", responses=_post_errors)
async def logout(body: Logout, request: Request, response: Response, web: Web) -> Session:
    web.sessions.pop(request.cookies.get(_COOKIE, ""), None)
    response.delete_cookie(_COOKIE, httponly=True, samesite="strict")
    return Session(account=None, accounts=DEVELOPMENT_ACCOUNTS, request_id=request.state.request_id)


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


def build_api() -> FastAPI:
    """注册契约不依赖运行中的应用、数据库或前端构建产物。"""
    api = FastAPI(
        title="AgentFoundry 开发后台",
        version="0.1.0",
        description="仅供本机开发与验收。每次请求生成独立 request_id，服务端按当前会话鉴权。",
    )
    api.include_router(router)
    return api
