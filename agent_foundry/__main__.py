import argparse
from pathlib import Path

from .bootstrap import StorageBackend, StorageUnavailable, start


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m agent_foundry", allow_abbrev=False)
    parser.add_argument("--storage", required=True, choices=list(StorageBackend))
    parser.add_argument("--sqlite-path", type=Path, help="SQLite 数据库文件路径")
    parser.add_argument(
        "--require-persistent-audit", action="store_true", help="要求存储支持持久审计"
    )
    args = parser.parse_args()
    try:
        app = start(
            StorageBackend(args.storage),
            sqlite_path=args.sqlite_path,
            require_persistent_audit=args.require_persistent_audit,
        )
    except StorageUnavailable as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")
    app.close()


if __name__ == "__main__":
    main()
