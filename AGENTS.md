# AgentFoundry

使用 Python 3.12+，在根目录运行 uv。产品代码显式标注类型，保持 mypy strict。
通过 Agent 接口替换调查实现，具体 CLI 协议留在适配器内。
仅使用脱敏的开发证据。离线测试使用 unittest，禁止默认调用真实模型或外部服务。

检查命令

    uv sync --locked
    uv run --locked --no-env-file ruff format --check .
    uv run --locked --no-env-file ruff check .
    uv run --locked --no-env-file mypy
    uv run --locked --no-env-file python -m unittest discover -s tests
