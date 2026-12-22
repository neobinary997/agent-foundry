import argparse
from contextlib import suppress
from pathlib import Path

from .bootstrap import StorageBackend, StorageUnavailable, start


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agent_foundry", allow_abbrev=False)
    parser.add_argument("--storage", required=True, choices=list(StorageBackend))
    parser.add_argument("--sqlite-path", type=Path, help="SQLite 数据库文件路径")
    parser.add_argument(
        "--require-persistent-audit", action="store_true", help="要求存储支持持久审计"
    )
    parser.add_argument("--web", action="store_true", help="启动本机开发后台")
    parser.add_argument("--port", type=int, default=8765, help="开发后台端口")
    args = parser.parse_args()
    try:
        backend = StorageBackend(args.storage)
        audit = args.require_persistent_audit
        if not args.web:
            start(backend, sqlite_path=args.sqlite_path, require_persistent_audit=audit).close()
            return
        import uvicorn

        from .channels.http import create_app
        from .channels.mock_identity import MockIdentitySource

        app = start(
            backend,
            sqlite_path=args.sqlite_path,
            require_persistent_audit=audit,
            identity_source=MockIdentitySource(),
        )
    except StorageUnavailable as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    try:
        static_dir = Path("frontend/dist")
        if not (static_dir / "index.html").is_file():
            print("前端尚未构建，仅启动 API。可在 frontend/ 执行 bun run dev。", flush=True)
        with suppress(KeyboardInterrupt):
            uvicorn.run(
                create_app(app, static_dir),
                host="127.0.0.1",
                port=args.port,
                access_log=False,
                proxy_headers=False,
            )
    finally:
        app.close()


if __name__ == "__main__":
    main()
