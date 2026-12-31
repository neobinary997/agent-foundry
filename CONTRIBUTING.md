# 参与开发

当前按 [MVP 协作约定](AGENTS.md)开发，按需查阅[本地运行说明](README.md#本地运行)。需要跟踪的新需求和缺陷写入[当前迭代](docs/iterations/current.md)，小改动直接处理。影响长期架构的选择补充[决策记录](docs/decisions/README.md)。

## 后端

- 沿用 [Maven 工程](pom.xml)。DTO、事件和消息优先采用 `record` 与 `sealed interface`，I/O 密集任务用虚拟线程。
- 管理 API 使用 [ApiResponse](src/main/java/com/agentfoundry/common/api/ApiResponse.java)，通过 [全局异常处理器](src/main/java/com/agentfoundry/common/exception/GlobalExceptionHandler.java)统一处理业务异常与参数校验。新增接口时按[权限矩阵](docs/business-rules.md#控制台认证与权限)更新[授权过滤链](src/main/java/com/agentfoundry/auth/AuthSecurityConfig.java)，未声明的访问默认拒绝。禁止吞异常。
- 协议测试可用 MockWebServer，避免依赖真实数据库或外部服务。

## 前端

- 沿用 [React、TypeScript 和 Vite](frontend/package.json)，开启严格类型检查，避免使用 `any`。页面和 [API 请求](frontend/src/api/) 分离。
- [基础组件](frontend/src/components/ui/)使用 shadcn/ui 官方源码。新增组件时在 `frontend/` 运行 `npx shadcn add <组件名>`，沿用 [base-nova 配置](frontend/components.json)。核对生成的导入路径，现有组件从 `cn` 包导入 `cn`。主题通过 [Tailwind CSS 入口](frontend/src/index.css)和[主题变量](frontend/src/styles/theme.css)统一维护。
- 业务页面按路由懒加载。管理列表与总览优先请求摘要，局部失败只重试关联查询。新增控制台页面时同步[前端路由](frontend/src/App.tsx)、[后端页面路径](src/main/java/com/agentfoundry/config/ConsoleWebConfig.java)和[镜像冒烟检查](scripts/check-readiness.sh)，验证直接打开子路由及刷新页面。
- [控制台组件](frontend/src/components/saas-ui/)组合基础组件，封装表单校验、未保存提醒、列表筛选和分页等通用行为。页面优先复用现有封装，业务规则放在基础组件目录之外。
- 新增、编辑和详情使用[居中弹窗](frontend/src/components/saas-ui/form-dialog.tsx)，长表单只滚动内容区。选择字段使用[统一下拉框](frontend/src/components/saas-ui/select.tsx)，区分空值选项与未选择状态。
- [技能编辑器](frontend/src/components/skill-editor.tsx)保留二进制资源引用。调整导入导出时一并检查[客户端](frontend/src/api/skills.ts)、[技能包契约](docs/design/skills.md)和[冒烟测试](scripts/check-postgres.mjs)。
- Playground 流式状态、错误和 `AbortController` 集中在 [usePlaygroundStream](frontend/src/hooks/use-playground-stream.ts)。密钥输入框禁止回填明文，编辑时提示“留空则保持不变”。

## 提交与评审

- 同一批可共用分支，例如 `feat/console-auth`。提交使用 `feat:`、`fix:`、`docs:`、`refactor:`、`test:` 或 `chore:` 前缀，简述改动与原因，可附本地任务编号。
- 按[改动范围验证](docs/workflow/development.md#开发与验证)。示例仅用占位配置和模拟数据。安全漏洞通过私密渠道联系维护者。
- 按[开发协作](docs/workflow/development.md#提交与评审)集中评审。获授权提 PR 时，以 `main` 为目标，按 [PR 模板](.github/pull_request_template.md)汇总本批结果和验证。

## 维护者发布流程

推送、打版本标签与部署分别遵循[授权范围](docs/workflow/development.md#推送发布与部署)。[CI](.github/workflows/ci.yml) 对 PR、`main` 推送和版本标签并行执行前端测试与构建、后端验证与打包、[pgvector 集成测试](scripts/check-pgvector.sh)，随后执行 Compose 配置检查及[隔离容器冒烟测试](scripts/check-readiness.sh)，并输出测试汇总。PR 仅只读验证；推送 `main` 或版本标签时，独立发布任务按最小权限（仅该任务持有 `packages: write`）[发布合并镜像](scripts/publish.sh) `ghcr.io/neobinary997/agent-foundry:sha-完整提交号`，确认 AMD64 和 ARM64 均可用后，`main` 更新 `latest`，版本标签推送更新同名镜像标签。

正式版本从已审查的提交推送形如 `v1.2.3` 的 Git 标签。不要移动已发布的版本标签。首次发布后核对镜像包的访问权限，派生仓库需调整 Compose 中的 GHCR 命名空间。[部署和回滚](docs/deployment.md)由维护者单独执行。
