"""Run from the workspace root with uv run --locked --no-env-file -m scripts.check."""

import argparse
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

TARGETS = ("apps/backend", "evals", "lab", "scripts")
POSTGRES = "postgres:17-alpine"


def static() -> None:
    for command in (
        ("ruff", "format", "--check", *TARGETS),
        ("ruff", "check", *TARGETS),
        ("mypy",),
    ):
        subprocess.run(command, check=True)


def offline() -> None:
    def deny_network(event: str, args: tuple[object, ...]) -> None:
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            raise RuntimeError(f"离线测试禁止网络访问 ({event})")

    # This process runs no external checks after installing the audit hook.
    sys.addaudithook(deny_network)
    for key in list(os.environ):
        if key.startswith(("OPSPILOT_", "LLM_", "FEISHU_", "OPENAI_", "PG")):
            del os.environ[key]
    suite = unittest.TestSuite()
    for directory in ("apps/backend/tests", "evals/tests", "lab/alerting"):
        tests = unittest.TestLoader().discover(directory)
        if not tests.countTestCases():
            raise SystemExit(f"{directory} 未发现测试")
        suite.addTests(tests)
    suite.addTests(unittest.TestLoader().loadTestsFromName("lab.loadtest.test_orders.EvidenceTest"))
    result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)


@contextmanager
def postgres_port():
    # No host volumes, shared development database, or automatic image pulls.
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--detach",
            "--rm",
            "--pull=never",
            "--tmpfs",
            "/var/lib/postgresql/data",
            "-e",
            "POSTGRES_DB=queue11_dev",
            "-e",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            "-p",
            "127.0.0.1::5432",
            POSTGRES,
        ],
        text=True,
    ).strip()
    try:
        address = subprocess.check_output(
            ["docker", "port", container, "5432/tcp"], text=True
        ).strip()
        host, _, port = address.partition(":")
        if host != "127.0.0.1" or not port.isdigit() or not 0 < int(port) <= 65535:
            raise RuntimeError("PostgreSQL 测试实例端口异常")
        for _ in range(30):
            probe = subprocess.run(
                ["docker", "exec", container, "pg_isready", "-q", "-h", host, "-U", "postgres"],
            )
            if probe.returncode == 0:
                yield port
                return
            time.sleep(1)
        raise RuntimeError("PostgreSQL 测试实例未就绪")
    finally:
        subprocess.run(["docker", "stop", container], check=True, stdout=subprocess.DEVNULL)


def postgres() -> None:
    print(f"PostgreSQL 专项启动，使用本机已有的 {POSTGRES}", flush=True)
    with postgres_port() as port:
        for name in (
            "test_queue",
            "test_queue_worker",
            "test_pipeline_transactions",
            "test_outbox",
        ):
            subprocess.run(
                [sys.executable, f"apps/backend/tests/{name}.py", "--postgres-port", port, "-v"],
                check=True,
                env={k: v for k, v in os.environ.items() if not k.startswith("PG")},
            )
    print("PostgreSQL 专项通过")


def installed() -> None:
    """Run the packaged product with only its locked runtime dependencies."""
    with tempfile.TemporaryDirectory() as directory:
        env = Path(directory) / "product"
        build_env = os.environ.copy()
        build_env.pop("VIRTUAL_ENV", None)
        subprocess.run(
            [
                "uv",
                "sync",
                "--quiet",
                "--locked",
                "--package",
                "opspilot",
                "--no-editable",
                "--no-dev",
            ],
            env={**build_env, "UV_PROJECT_ENVIRONMENT": str(env)},
            check=True,
        )
        with postgres_port() as port:
            subprocess.run(
                [str(env / "bin/python"), "-I", "-", port],
                input=Path("scripts/installed.py").read_bytes(),
                cwd=directory,
                env={"PATH": os.environ["PATH"]},
                check=True,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, epilog="任一检查失败返回非零退出码。")
    parser.add_argument(
        "level",
        nargs="?",
        default="local",
        choices=("local", "static", "offline", "postgres", "installed", "live"),
        help="默认 static + offline。postgres 和 installed 需要本地 Docker 与 postgres:17-alpine。"
        "live 仅访问已获授权的本机 orders 开发服务。",
    )
    parser.add_argument("--allow-dev", action="store_true", help="确认本机 18080 是已授权实验环境")
    args = parser.parse_args()
    if (args.level == "live") != args.allow_dev:
        parser.error("开发环境联调须同时指定 live --allow-dev")
    if args.level == "installed":
        installed()
        return
    if args.level == "postgres":
        postgres()
        return
    print("PostgreSQL 专项未执行，使用 postgres 单独运行", flush=True)
    if args.level in ("local", "static"):
        static()
    if args.level in ("local", "offline"):
        offline()
    if args.level == "live":
        subprocess.run(
            [sys.executable, "-m", "unittest", "lab.loadtest.test_orders.OrdersTest"], check=True
        )


if __name__ == "__main__":
    main()
