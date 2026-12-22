import argparse
import base64
import os
from contextlib import suppress
from pathlib import Path

from .bootstrap import StorageBackend, StorageUnavailable, start
from .framework.resources.providers import InvalidConfig, validate_binding


def channel_key(encoded: str | None) -> bytes | None:
    """部署密钥缺失或无效时仍开放管理入口，凭据相关操作安全失败。"""
    if not encoded:
        return None
    try:
        key = base64.b64decode(encoded, validate=True)
    except ValueError:
        return None
    return key if len(key) == 32 else None


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agent_foundry", allow_abbrev=False)
    parser.add_argument("--storage", required=True, choices=list(StorageBackend))
    parser.add_argument("--sqlite-path", type=Path, help="SQLite 数据库文件路径")
    parser.add_argument(
        "--require-persistent-audit", action="store_true", help="要求存储支持持久审计"
    )
    parser.add_argument("--web", action="store_true", help="启动本机开发后台")
    parser.add_argument("--port", type=int, default=8765, help="开发后台端口")
    parser.add_argument(
        "--retain-messages", action="store_true", help="允许留存消息正文，供后台试调和渠道回复"
    )
    parser.add_argument(
        "--retain-native-history", action="store_true", help="允许留存引擎原生历史以支持连续追问"
    )
    parser.add_argument(
        "--model-binding",
        nargs=2,
        action="append",
        default=[],
        metavar=("URL", "env:NAME"),
        help="为模型服务地址授权一个环境变量引用，可为不同地址重复指定。禁止填写密钥值",
    )
    login = parser.add_mutually_exclusive_group()
    login.add_argument("--dev-login", action="store_true", help="仅在隔离开发环境允许免密选择账号")
    login.add_argument("--password-file", type=Path, help="Web 账号密码哈希 JSON 文件")
    args = parser.parse_args()
    providers: dict[str, str] = {}
    for endpoint, reference in args.model_binding:
        try:
            validate_binding(endpoint, reference)
        except InvalidConfig as error:
            parser.error(str(error))
        if endpoint in providers:
            parser.error("同一模型服务地址只能绑定一次")
        providers[endpoint] = reference
    try:
        backend = StorageBackend(args.storage)
        audit = args.require_persistent_audit
        if not args.web:
            start(backend, sqlite_path=args.sqlite_path, require_persistent_audit=audit).close()
            return
        import uvicorn

        from .channels import ExternalIdentity, MockIdentitySource
        from .channels.http import create_app
        from .channels.mock_identity import DEVELOPMENT_ACCOUNTS

        application_id = "console"
        bindings = [
            (ExternalIdentity("web", application_id, account.value), account)
            for account in DEVELOPMENT_ACCOUNTS
        ]
        app = start(
            backend,
            sqlite_path=args.sqlite_path,
            require_persistent_audit=audit,
            identity_source=MockIdentitySource(bindings=bindings),
            provider_credentials=providers,
            retain_messages=args.retain_messages,
            retain_native_history=args.retain_native_history,
            # 取出后不再由后续启动的 SDK 子进程继承。
            channel_key=channel_key(os.environ.pop("AGENT_FOUNDRY_CHANNEL_KEY", None)),
        )
    except StorageUnavailable as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    try:
        static_dir = Path("frontend/dist")
        if not (static_dir / "index.html").is_file():
            print("前端尚未构建，仅启动 API。可在 frontend/ 执行 bun run dev。", flush=True)
        with suppress(KeyboardInterrupt):
            try:
                web = create_app(
                    app,
                    static_dir,
                    application_id=application_id,
                    dev_login=args.dev_login,
                    password_file=args.password_file,
                )
            except ValueError as exc:
                parser.error(str(exc))
            uvicorn.run(
                web,
                host="127.0.0.1",
                port=args.port,
                access_log=False,
                proxy_headers=False,
            )
    finally:
        app.close()


if __name__ == "__main__":
    main()
