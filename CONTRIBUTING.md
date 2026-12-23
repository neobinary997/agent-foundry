# 参与开发

当前按 [MVP 协作约定](AGENTS.md)开发，按需查阅[本地运行说明](README.md#本地运行)。需要跟踪的新需求和缺陷使用 [Issue 模板](https://github.com/neobinary997/agent-foundry/issues/new/choose)，小改动可直接说明目标和验证结果。影响长期架构的选择补充[决策记录](docs/decisions/README.md)。

## 后端

- 沿用 [Maven 工程](backend/pom.xml)。DTO、事件和消息优先采用 `record` 与 `sealed interface`，I/O 密集任务用虚拟线程。
- 管理 API 使用 [ApiResponse](backend/src/main/java/com/agentfoundry/common/api/ApiResponse.java)，通过 `@RestControllerAdvice` 统一处理业务异常与参数校验。禁止吞异常。
- 协议测试可用 MockWebServer，避免依赖真实数据库或外部服务。

## 前端

- 沿用 [React、TypeScript 和 Vite](frontend/package.json)，开启严格类型检查，避免使用 `any`。页面和 [API 请求](frontend/src/api/) 分离。
- 修改页面前查阅同类页面、[控制台组件](frontend/src/components/saas-ui/)和[样式](frontend/src/styles/)。复用现有布局、列表和表单，保持 Tailwind CSS 4 与 shadcn/ui base-nova 的紧凑风格。
- Playground 流式状态、错误和 `AbortController` 集中在 [usePlaygroundStream](frontend/src/hooks/use-playground-stream.ts)。密钥输入框禁止回填明文，编辑时提示“留空则保持不变”。

## 提交与评审

- 分支采用 `<类型>/<主 Issue 编号>-<简短主题>`，例如 `feat/123-user-login`。无 Issue 时省略编号。提交使用 `feat:`、`fix:`、`docs:`、`refactor:`、`test:` 或 `chore:` 前缀，简述改动与原因，有关联任务时在末尾引用 `#编号`。
- 按[改动范围验证](docs/workflow/development.md#开发与验证)。示例仅用占位配置和模拟数据。安全漏洞通过私密渠道联系维护者。
- PR 目标为 `main`。按 [PR 模板](.github/pull_request_template.md)简述交付结果和验证。每个可随合并关闭的任务单独写 `Closes #123`，部分交付、待独立验收或关联 Epic 用 `Refs #123`。
- [集中评审](docs/workflow/development.md#提交与评审)后，按[验收与合并](docs/workflow/development.md#验收与合并)处理授权和任务状态。

## 维护者发布流程

[CI](.github/workflows/ci.yml) 验证 PR。推送到 `main` 并通过验证后，发布两个 GHCR 镜像的 `sha-完整提交号` 标签，确认 AMD64 和 ARM64 均可用后更新 `latest`。

正式版本从已审查的提交推送形如 `v1.2.3` 的 Git 标签。CI 发布同名镜像标签，保留 `latest`。不要移动已发布的版本标签。首次发布后核对两个包的访问权限，派生仓库需调整 Compose 中的 GHCR 命名空间。[部署和回滚](docs/deployment.md)由维护者单独执行。
