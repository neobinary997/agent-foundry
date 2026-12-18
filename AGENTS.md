# OpsPilot

## Python 工程规范

- 在仓库根目录使用 uv 和 Python 3.12+。根 `pyproject.toml` 管理工作区、开发工具及检查规则，`apps/backend/pyproject.toml` 声明产品依赖，提交依赖变更时同步 `uv.lock`。
- 名词与 `GLOSSARY.md` 对齐。类用 PascalCase，函数、模块和变量用 snake_case，常量用 UPPER_CASE。用稳定类型表达业务状态，文案只用于展示。包的 `__init__.py` 提供公共接口，禁止导入时启动服务或访问外部系统。
- 内部时间使用带时区的 UTC，展示时转换时区。运行配置在入口读取、校验并注入。用显式类型标注产品代码，不以 Any 或忽略规则绕过检查。
- 只捕获能处理的异常，保留异常链，在协议边界转换为脱敏错误。使用标准 logging 记录诊断编号、阶段和结果，禁止记录凭据与原始敏感数据。异步路径避免阻塞 I/O。
- 用 unittest 从公开行为验证成功、失败和恢复路径。修复缺陷先写回归用例。离线测试只用合成配置、隔离存储和开发快照，外部联调须明确启用。严禁用正式盲测样本调试。

从干净检出安装锁定依赖后，在根目录用统一入口执行检查。任一检查失败均返回非零退出码。

```bash
uv sync --locked --package opspilot
uv run --locked --no-env-file -m scripts.check
```

默认依次执行 `static`（Ruff 格式、lint、mypy strict）和 `offline`（后端、评分、告警及开发快照测试），也可追加级别名单独执行。

- `offline` 包含 [架构测试](apps/backend/tests/test_architecture.py)。Runtime 不依赖业务或外部 SDK，规则只接收证据，HTTP 映射留在入口。禁止产品导入实验与评分包、跨模块调用私有方法、绕过任务调度、添加循环依赖。历史违规随对应任务清除，不增加豁免。动态导入、调用别名及间接转发仍需评审和行为测试。
- `postgres` 使用本机已有的 `postgres:17-alpine`，以临时容器、内存数据和随机回环端口运行并发与恢复专项。SQLite 测试通过不代表此项已运行。
- `live --allow-dev` 只检查已确认的本机 orders 实验服务（18080）。真实模型和飞书仍须按 README 单独授权并显式启用，统一入口不会调用这些服务。

[CI](.github/workflows/checks.yml) 为 PR 和 main 分别报告 `check-static`、`check-offline`、`check-postgres`。建议三项均设为合并必需检查，未运行不能视为通过。真实联调单独记录。

## Agent skills

### Issue tracker

规格、任务和进度沿用 [OpsPilot GitHub Issues](https://github.com/neobinary997/OpsPilot/issues)。读写和依赖约定见 [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)。

### Triage labels

五个分诊标签表示处理状态，标题中的 P0、P1、P2 表示交付优先级。映射见 [docs/agents/triage-labels.md](docs/agents/triage-labels.md)。

### Domain docs

项目采用单领域结构，先读根目录 [GLOSSARY.md](GLOSSARY.md)。相关设计、验收与决策记录见 [docs/agents/domain.md](docs/agents/domain.md)。
