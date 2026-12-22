"""交互式创建本机登录配置，避免口令进入命令行。"""

import argparse
import json
import os
from getpass import getpass

from agent_foundry.channels.mock_identity import Account

from .passwords import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="新建 Web 登录密码文件，不覆盖已有配置")
    parser.add_argument("path")
    parser.add_argument("accounts", nargs="+", choices=list(Account))
    args = parser.parse_args()
    hashes: dict[str, str] = {}
    for account in args.accounts:
        password = getpass(f"{account} 的密码：")
        if not password.strip() or len(password) > 1024 or password != getpass("再次输入："):
            parser.error("密码为空、过长或两次输入不一致")
        hashes[account] = hash_password(password)
    try:
        with os.fdopen(os.open(args.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(hashes, f)
    except OSError:
        parser.error("无法新建密码文件，请检查路径、写入权限和文件是否已存在")


if __name__ == "__main__":
    main()
