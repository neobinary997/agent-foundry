# 参与开发

按[任务导航](AGENTS.md#按任务查阅)选读相关约束，按[本地运行说明](README.md#本地运行)配置环境。从最新 `main` 创建独立分支。较大的行为变化先用 Issue 说明场景和验收标准。

## 后端

- 沿用 [Maven 工程](backend/pom.xml)。DTO、事件和消息优先采用 `record` 与 `sealed interface`，I/O 密集任务用虚拟线程。
- 管理 API 使用 [ApiResponse](backend/src/main/java/com/agentfoundry/common/api/ApiResponse.java)，通过 `@RestControllerAdvice` 统一处理业务异常与参数校验。禁止吞异常。
- 修复缺陷时先复现，补充回归测试。协议测试可用 MockWebServer，避免依赖真实数据库或外部服务。

## 前端

- 沿用 [React、TypeScript 和 Vite](frontend/package.json)，开启严格类型检查，避免使用 `any`。页面和 [API 请求](frontend/src/api/) 分离。
- 修改页面前查阅同类页面、[控制台组件](frontend/src/components/saas-ui/)和[样式](frontend/src/styles/)。复用现有布局、列表和表单，保持 Tailwind CSS 4 与 shadcn/ui base-nova 的紧凑风格。
- Playground 流式状态、错误和 `AbortController` 集中在 [usePlaygroundStream](frontend/src/hooks/use-playground-stream.ts)。密钥输入框禁止回填明文，编辑时提示“留空则保持不变”。

## 提交与评审

提交前运行 `make check`、`make build` 和 `git diff --check`。使用 `feat:`、`fix:`、`docs:`、`refactor:`、`test:` 或 `chore:` 前缀。PR 写清原因、验证结果和回滚影响。示例使用占位配置和模拟数据，避免附带业务消息和完整日志。安全漏洞通过私密渠道联系维护者。

## 维护者发布流程

[CI](.github/workflows/ci.yml) 验证 PR。推送到 `main` 并通过验证后，发布两个 GHCR 镜像的 `sha-完整提交号` 标签，确认 AMD64 和 ARM64 均可用后更新 `latest`。

正式版本从已审查的提交推送形如 `v1.2.3` 的 Git 标签。CI 发布同名镜像标签，保留 `latest`。不要移动已发布的版本标签。首次发布后核对两个包的访问权限，派生仓库需调整 Compose 中的 GHCR 命名空间。[部署和回滚](docs/deployment.md)由维护者单独执行。
