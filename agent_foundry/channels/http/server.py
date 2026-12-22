import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agent_foundry.channels.identity import DenialReason, IdentityRejected

from .passwords import load_hashes
from .routes import WEB_CHANNEL, WebApplication, WebState, build_api
from .schemas import Error

_LOGGER = logging.getLogger(__name__)
_MESSAGES = {
    400: "请求格式错误",
    401: "请先登录",
    403: "权限不足",
    404: "请求不存在",
    405: "请求方法不支持",
    409: "映射已存在或发生变化，请刷新后核对",
    500: "服务暂时不可用",
}


def _error(status: int, request_id: str, message: str | None = None) -> JSONResponse:
    payload = Error(error=message or _MESSAGES[status], request_id=request_id)
    return JSONResponse(
        payload.model_dump(), status_code=status, headers={"Cache-Control": "no-store"}
    )


def create_app(
    host: WebApplication,
    static_dir: Path | None = None,
    *,
    application_id: str,
    dev_login: bool = False,
    password_file: Path | None = None,
) -> FastAPI:
    if dev_login and password_file is not None:
        raise ValueError("密码配置与调试登录不能同时启用")
    api = build_api()
    api.state.web = WebState(host, application_id, dev_login, load_hashes(password_file))

    def deny(request: Request, status: int, reason: DenialReason) -> JSONResponse:
        request_id = request.state.request_id
        host.record_channel_denial(
            WEB_CHANNEL, request_id, reason, getattr(request.state, "context", None)
        )
        return _error(status, request_id)

    @api.middleware("http")
    async def handle_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = uuid4().hex
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        try:
            if request.method == "POST":
                origin = request.headers.get("origin")
                if origin and origin != f"http://{request.headers.get('host')}":
                    return deny(request, 403, "permission_denied")
                media_type = (
                    request.headers.get("content-type", "").partition(";")[0].strip().lower()
                )
                length = request.headers.get("content-length", "")
                if (
                    media_type != "application/json"
                    or not length.isdecimal()
                    or not 0 < int(length) <= 16384
                ):
                    return deny(request, 400, "invalid_input")
            response = await call_next(request)
        except Exception as error:
            # 不记录异常正文、原始请求或凭据。
            _LOGGER.error(
                "后台操作失败 request_id=%s type=%s", request.state.request_id, type(error).__name__
            )
            return _error(500, request.state.request_id)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.exception_handler(RequestValidationError)
    @api.exception_handler(400)
    async def invalid_request(request: Request, error: Exception) -> Response:
        return deny(request, 400, "invalid_input")

    @api.exception_handler(IdentityRejected)
    async def rejected(request: Request, error: IdentityRejected) -> Response:
        request.state.request_id = error.request_id
        return deny(request, 401, "unauthenticated")

    @api.exception_handler(401)
    async def anonymous(request: Request, error: Exception) -> Response:
        return deny(request, 401, "unauthenticated")

    @api.exception_handler(PermissionError)
    async def forbidden(request: Request, error: PermissionError) -> Response:
        # 业务层已按同一请求 ID 记录权限决定。
        return _error(403, request.state.request_id)

    @api.exception_handler(404)
    async def not_found(request: Request, error: Exception) -> Response:
        path = request.url.path
        if (
            static_dir is not None
            and request.method == "GET"
            and not path.startswith(("/api/", "/static/"))
            and (static_dir / "index.html").is_file()
        ):
            return FileResponse(static_dir / "index.html")
        if path.startswith(("/api/models/", "/api/agents/")):
            return _error(404, request.state.request_id, "当前范围内找不到该版本，请刷新后核对")
        if path in ("/api/channel-instances/target", "/api/channel-instances/bind-target"):
            return _error(404, request.state.request_id, "实例或草稿版本不存在，请刷新后核对")
        if path == "/api/channel-instances/enable":
            return _error(404, request.state.request_id, "实例不存在或尚未绑定目标，请刷新后核对")
        return _error(404, request.state.request_id)

    @api.exception_handler(409)
    async def conflict(request: Request, error: Exception) -> Response:
        if request.url.path.startswith("/api/models/"):
            return _error(
                409,
                request.state.request_id,
                "请核对服务地址、模型编码和配置版本，地址不能包含凭据或查询参数",
            )
        if request.url.path.startswith("/api/agents/"):
            return _error(
                409,
                request.state.request_id,
                "草稿版本已变化或配置不兼容，请刷新后核对引擎和模型版本",
            )
        if request.url.path in (
            "/api/channel-instances/target",
            "/api/channel-instances/bind-target",
        ):
            return _error(409, request.state.request_id, "草稿不可用或映射已变更，请刷新后核对")
        if request.url.path.startswith("/api/channel-instances/"):
            message = (
                "应用已存在或配置无效，请核对 App ID 和接入参数"
                if request.url.path.endswith("/create")
                else "配置无效或实例状态已改变，请刷新后核对"
            )
            return _error(409, request.state.request_id, message)
        return _error(409, request.state.request_id)

    @api.exception_handler(405)
    async def method_not_allowed(request: Request, error: Exception) -> Response:
        return _error(405, request.state.request_id)

    if static_dir is not None and (static_dir / "static").is_dir():
        api.mount("/static", StaticFiles(directory=static_dir / "static"))
    return api
