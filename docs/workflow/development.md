# 开发协作

## 分支与工作区

先检查分支和未提交改动，保留已有成果。同批默认共用工作分支，需要隔离时使用 worktree。按主工作区的[协作入口](../../AGENTS.md)和[当前迭代](../iterations/current.md)接续工作。

## 开发与验证

先验证主要操作。修复缺陷时尽量先复现，再复测同一场景。涉及越权、泄密或数据损坏时，加验对应保护措施。

| 实际改动 | 本批基础验证 |
| --- | --- |
| 文档、模板 | 检查差异、链接、锚点及规则一致性，无需构建应用 |
| 后端 | 在仓库根目录跑相关测试，如 `mvn -Dtest=类名 test`。共享逻辑影响面不清时集中跑 `mvn test` |
| 前端 | 验证主要操作，在 `frontend/` 跑 `npm run build`，含类型检查，复用相关测试 |
| 脚本、配置 | 检查语法和受影响的路径，可用模拟响应 |
| 整体验收、打包 | 一次验证跨端关键流程，按交付范围运行 `make check`、`make build`（含前后端测试），涉及知识库向量存储时运行 `bash scripts/check-pgvector.sh` |

[Makefile](../../Makefile) 的 `make test`、`make build` 与[当前 CI](../../.github/workflows/ci.yml) 均已运行前端 Node 测试；CI 额外通过 [pgvector 集成测试脚本](../../scripts/check-pgvector.sh)验证向量入库与召回，并向 GitHub Actions Step Summary 输出测试汇总。

**知识库集成测试**　[KnowledgePostgresTest](../../src/test/java/com/agentfoundry/knowledge/KnowledgePostgresTest.java) 会执行 Flyway 迁移，只能使用已启用 pgvector、可丢弃的本机专用库。本地有 Docker 时可直接运行 `bash scripts/check-pgvector.sh` 自动启停临时容器；也可手工配置 `TEST_PGVECTOR_URL=jdbc:postgresql://127.0.0.1:<端口>/knowledge_test`、`TEST_PGVECTOR_USER` 和 `TEST_PGVECTOR_PASSWORD` 后运行 `mvn -Dtest=KnowledgePostgresTest test`。URL 未设置或格式不匹配时测试会跳过。

同批共用检查结果，修复后只重跑受影响部分。交付前核对差异并执行 `git diff --check`。保留现有测试、类型检查和 CI。失败先定位原因，不跳过失败用例或放宽检查。说明未通过或未验证的部分和影响。

## 提交与评审

按[提交规范](../../CONTRIBUTING.md#提交与评审)将能一起交付和回退的改动批量提交，默认集中评审本地差异。无需逐项提 PR 或等待远程检查。

- **本批修复**　主流程不可用、明确验收项缺失、实际回归或兼容冲突、越权、泄密、数据损坏及必需检查失败。
- **集中加固**　值得复查的非阻断问题记入[待加固清单](../iterations/hardening.md)，功能稳定后集中判断。

## 验收与合并

任务验收通过后，将开发分支的已完成代码合入本地 `main`，同批任务可一起合入。核对提交已包含在 `main` 中，按[状态与交接](issue-management.md#状态与交接)更新任务表。已有 PR 保留用户指定的合并限制。

只要求评审时不合并。已授权通过后合并的批次，按依赖顺序处理并核对必要 CI，无需逐项再问。

## 推送、发布与部署

- **开发推送**　用户明确要求推送或合入远程 `main` 时，授权包含[现有 CI 的验证和镜像发布](../../CONTRIBUTING.md#维护者发布流程)，无需另行确认。当前流程到镜像仓库为止。
- **正式版本**　推送 `v1.2.3` 这类 Git 标签需单独授权，按[维护者发布流程](../../CONTRIBUTING.md#维护者发布流程)执行。
- **部署**　按目标环境和实际影响判断。直接操作或通过自动化在生产环境启动、升级、回滚服务或切换流量，都算生产部署。若生产环境会自动跟随 `latest` 更新，推送也会触发生产部署。仅操作开发环境，目标不明时先核实。

推送授权不包含部署、数据库迁移或删除数据，这些操作须另获授权。
