# 参与开发

当前按 [MVP 协作约定](AGENTS.md)开发，按需查阅[本地运行说明](README.md#本地运行)。需要跟踪的新需求和缺陷写入[当前迭代](docs/iterations/current.md)，小改动直接处理。影响长期架构的选择补充[决策记录](docs/decisions/README.md)。

## 后端

- 沿用 [Maven 工程](pom.xml)。DTO、事件和消息优先采用 `record` 与 `sealed interface`，I/O 密集任务用虚拟线程。
- 管理 API 使用 [ApiResponse](src/main/java/com/agentfoundry/common/api/ApiResponse.java)，通过 `@RestControllerAdvice` 统一处理业务异常与参数校验。禁止吞异常。
- 协议测试可用 MockWebServer，避免依赖真实数据库或外部服务。

## 前端

- 沿用 [React、TypeScript 和 Vite](frontend/package.json)，开启严格类型检查，避免使用 `any`。页面和 [API 请求](frontend/src/api/) 分离。
- 修改页面前查阅同类页面、[控制台组件](frontend/src/components/saas-ui/)和[样式](frontend/src/styles/)。复用现有布局、列表和表单，保持 Tailwind CSS 4 与 shadcn/ui base-nova 的紧凑风格。
- 新增、编辑和详情使用[居中弹窗](frontend/src/components/saas-ui/form-dialog.tsx)，长表单只滚动内容区。选择字段使用[统一下拉框](frontend/src/components/saas-ui/select.tsx)，区分空值选项与未选择状态。
- Playground 流式状态、错误和 `AbortController` 集中在 [usePlaygroundStream](frontend/src/hooks/use-playground-stream.ts)。密钥输入框禁止回填明文，编辑时提示“留空则保持不变”。

## 提交与评审

- 同一批可共用分支，例如 `feat/console-auth`。提交使用 `feat:`、`fix:`、`docs:`、`refactor:`、`test:` 或 `chore:` 前缀，简述改动与原因，可附本地任务编号。
- 按[改动范围验证](docs/workflow/development.md#开发与验证)。示例仅用占位配置和模拟数据。安全漏洞通过私密渠道联系维护者。
- 按[开发协作](docs/workflow/development.md#提交与评审)集中评审。获授权提 PR 时，以 `main` 为目标，按 [PR 模板](.github/pull_request_template.md)汇总本批结果和验证。

## 维护者发布流程

推送、打版本标签与部署分别遵循[授权范围](docs/workflow/development.md#推送发布与部署)。[CI](.github/workflows/ci.yml) 验证 PR。推送到 `main` 并通过验证后，发布合并镜像 `ghcr.io/neobinary997/agent-foundry` 的 `sha-完整提交号` 标签，确认 AMD64 和 ARM64 均可用后更新 `latest`。

正式版本从已审查的提交推送形如 `v1.2.3` 的 Git 标签。CI 发布同名镜像标签，保留 `latest`。不要移动已发布的版本标签。首次发布后核对镜像包的访问权限，派生仓库需调整 Compose 中的 GHCR 命名空间。[部署和回滚](docs/deployment.md)由维护者单独执行。
