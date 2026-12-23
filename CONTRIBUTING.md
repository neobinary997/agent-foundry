# 参与开发

1. 阅读 [工程约定](AGENTS.md) 和[架构设计](docs/architecture.md)，从最新 `main` 创建独立分支。较大的行为变化先用 Issue 说明场景和验收标准。
2. 按[本地运行说明](README.md)配置环境。修复缺陷时先复现并补充回归测试。后端使用 MyBatis XML，已执行的 Flyway 脚本保持不变。修改业务规则、数据库或模块边界时同步更新对应文档。
3. 提交前运行 `make check`、`make build` 和 `git diff --check`。提交信息采用 `feat:`、`fix:`、`docs:`、`test:` 等前缀。PR 写清改动原因、验证结果和回滚影响。
4. 使用占位配置和模拟数据。不要提交本地配置、真实凭据、业务消息或完整日志。涉及安全漏洞时通过私密渠道联系维护者。

## 维护者发布流程

PR 仅验证脚本、类型、单元测试、JAR、前端构建、两种 Compose 配置和运行镜像。推送到 `main` 验证通过后，CI 使用仓库的短期令牌向 GHCR 发布 `agent-foundry-backend` 和 `agent-foundry-frontend`。两个镜像均标记为 `sha-完整提交号`，确认各自包含 `linux/amd64` 与 `linux/arm64` 后更新 `latest`。

正式版本从已审查的提交推送形如 `v1.2.3` 的 Git 标签。CI 验证后发布同名镜像标签，不移动 `latest`。不要移动已发布的版本标签。工作流不接触部署机和实际数据库。首次发布后核对两个包的访问权限。派生仓库需要在 Compose 中同步修改 GHCR 命名空间。
