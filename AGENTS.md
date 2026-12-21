# AgentFoundry

使用 Python 3.12+，在根目录运行 uv。产品代码显式标注类型，保持 mypy strict。
业务 Agent 按 ID 和版本注册，Runtime 按引擎名注册。SDK 协议留在适配器内。
仅使用脱敏的开发证据。离线测试使用 unittest，禁止默认调用真实模型或外部服务。

选任务看[总路线图 #92](https://github.com/neobinary997/agent-foundry/issues/92) 和[基座依赖 #93](https://github.com/neobinary997/agent-foundry/issues/93)。
修改模块边界或授权时先读[架构第 4、6、7 节](docs/architecture.md)和 [ADR 0001](docs/adr/0001-agent-framework.md)。

本地检查与 [Offline checks](.github/workflows/ci.yml) 一致。改动 Runtime、MCP 或 Skills 时另按[双 SDK 回归基线](docs/architecture.md#双-sdk-回归基线)显式联调。

    uv sync --locked
    uv run --locked --offline --no-env-file ruff format --check .
    uv run --locked --offline --no-env-file ruff check .
    uv run --locked --offline --no-env-file mypy
    uv run --locked --offline --no-env-file python -m unittest discover -s tests
