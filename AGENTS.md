# AgentFoundry

## 选择任务

[架构文档](docs/architecture.md)是设计和验收的唯一依据。[术语表](GLOSSARY.md)解释概念，[ADR 0001](docs/adr/0001-agent-framework.md)记录决策理由。发现架构内部矛盾时先提出问题，由项目负责人决定后再修改架构。

查看[第一阶段任务](https://github.com/neobinary997/agent-foundry/issues?q=is%3Aissue%20is%3Aopen%20label%3Aready-for-agent%20%22第一阶段%22%20in%3Atitle%20sort%3Acreated-asc)的 GitHub 阻塞关系，优先选择所有前置均已完成的任务。阶段验收见 [#162](https://github.com/neobinary997/agent-foundry/issues/162)。第一阶段验证内存与 SQLite 的基础能力，完整架构验收仍以第 8 节为准。

## 实施边界

- 在项目根目录使用 uv 和 Python 3.12+。产品代码显式标注类型，保持 mypy strict。重构无需兼容旧 API、配置格式、模块路径或数据库结构。
- 改动模块边界前读[第 1.4 节](docs/architecture.md#14-模块依赖与代码组织)、[第 2 节](docs/architecture.md#启动与存储)和 ADR 0001。入口负责装配，应用定义业务规则，基座定义契约，SDK 和数据库驱动留在各自的适配器内。
- 启动时显式选择存储，按引擎名注册 Runtime，按 ID 和修订注册可信评测器。Agent 定义和资源修订从统一存储读取，进程内注册表可重建。
- 修改版本、授权或留存时核对[第 4 节](docs/architecture.md#创建与发布)、[第 5 节](docs/architecture.md#执行与追问)、[第 6 节](docs/architecture.md#授权与隔离)和[第 7 节](docs/architecture.md#可观测性与审计)。创建和调试无需评测方案，正式发布必须核验证据。新增或修改行为时同步核对[验收场景](docs/architecture.md#8-架构验收)。

## 离线检查

仅使用合成样本或脱敏的开发证据。默认测试使用 unittest，禁止默认调用真实模型或外部服务。

本地检查与 [Offline checks](.github/workflows/ci.yml) 一致。改动 Runtime、MCP 或 Skills 时另按[双 SDK 回归基线](docs/architecture.md#双-sdk-回归基线)显式联调。

    uv sync --locked
    uv run --locked --offline --no-env-file ruff format --check .
    uv run --locked --offline --no-env-file ruff check .
    uv run --locked --offline --no-env-file mypy
    uv run --locked --offline --no-env-file python -m unittest discover -s tests
