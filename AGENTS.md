# AgentFoundry 开发协作约定

## 文档索引与设计依据

| 要确认的内容 | 查阅位置 |
|---|---|
| 产品行为、模块边界与验收规则 | [架构设计](docs/architecture.md) · [架构验收](docs/architecture.md#8-架构验收) |
| 阶段顺序、判定与取证 | [五阶段路线图](docs/roadmap.md) · [统一判定规则](docs/roadmap.md#decision) · [验收记录模板](docs/roadmap.md#record) |
| 分阶段操作步骤与通过标准 | [P1 基座](docs/acceptance/p1.md) · [P2 飞书调试](docs/acceptance/p2.md) · [P3 离线评测](docs/acceptance/p3.md) · [P4 发布治理](docs/acceptance/p4.md) · [P5 综合验收](docs/acceptance/p5.md) |
| 单项交付范围、验收条件和直接依赖 | [GitHub Issues](https://github.com/neobinary997/agent-foundry/issues) 中的任务正文和 `Blocked by` |

[架构设计](docs/architecture.md)是产品设计和验收的唯一事实来源。路线图安排交付顺序，Issue 界定本次交付范围。路线图、Issue、代码或测试与架构冲突时，以架构为准，不为历史实现保留兼容路径。

发现架构内部矛盾或需要改变设计时，先列出相关条款、影响和建议，交由项目负责人决定。确认后先更新架构，再实施受影响的改动。

## 选择与执行任务

**阶段优先级。** P1～P4 以跑通当前阶段的核心流程为首要目标。实现和审查以满足当前任务验收条件为限，额外校验只覆盖影响核心流程的关键风险。生产级加固、穷举边界条件和细粒度校验，等到 P5 明确启动生产级加固工作后再做，不作为前期任务的交付门槛。

1. 优先处理用户指定的任务。自主选题时，从 [GitHub Issues](https://github.com/neobinary997/agent-foundry/issues?q=is%3Aissue%20is%3Aopen%20label%3Aready-for-agent) 中选择直接前置均已完成的任务。查看 `Blocked by` 关系，不能仅凭标签判断可开工。
2. 阅读任务正文和验收条件，在[路线图](docs/roadmap.md)定位所属阶段，查对应手册的子场景和架构原文。核对直接前置任务的交付结果，检查工作区已有改动。前置未满足时说明缺口，先推进不受阻的工作。
3. 只修改本次交付所需的内容。影响面大的改动先说明方案和影响，获得确认后再实施。已明确授权的范围无需重复确认。

## 开发与依赖

- 在仓库根目录使用 Python 3.12+ 和 uv。用 `uv sync` 同步环境、`uv run` 执行命令、`uv add` 添加依赖。新增依赖前说明必要性。
- 产品代码显式标注类型，保持 mypy 严格检查。按[架构第 1.4 节](docs/architecture.md#14-模块依赖与代码组织)检查导入方向，随功能建立目录和契约。

## 前后端协作

所有涉及 Web 前后端交互的任务，先确定 HTTP 接口契约，再并行开发。

1. **定义契约。** 先核对已有接口。新增或变更接口时，在 [FastAPI 路由](agent_foundry/channels/http/routes.py)和 [Pydantic 模型](agent_foundry/channels/http/schemas.py)中明确请求方法、路径、参数、鉴权要求、成功响应、错误结构和状态码。
2. **同步契约。** 在仓库根目录运行 `make api`，从后端定义生成 [OpenAPI 契约](agent_foundry/channels/http/openapi.json)，再生成[前端类型](frontend/src/api.d.ts)。核对差异，将两份生成文件随接口定义一同交付，禁止手改。开发中若契约变化，先重新生成并同步给双方。
3. **并行实现。** 契约确定后，后端按契约实现业务逻辑和接口测试，前端在 `frontend/` 引用生成类型开发页面和请求逻辑。前端可用符合契约的合成响应先行验证，无需等待后端实现完成。
4. **联调验收。** 在根目录运行 `make check`，在 `frontend/` 依次运行 `bun run api --check` 和 `bun run build`。用实际开发接口联调本次任务的成功和关键失败路径，合成响应不能代替联调。

## 测试与审查

- 按验收条件逐项实施 TDD。先通过公共接口写出能复现缺口的失败测试，再做最小实现，测试通过后重构。多种实现复用同一组契约测试。
- 开发联调和业务验收统一使用[五个固定账号](docs/architecture.md#mock-identity)，通过 `MockIdentitySource()` 和公共入口取得身份，不自行拼装管理权限。仅底层身份、授权及异常契约可按需构造隔离样本。
- 默认使用 `unittest` 离线验证，使用合成样本或脱敏开发数据。默认检查不调用真实模型或外部服务。
- 完成前审查差异，对照[架构第 8 节](docs/architecture.md#8-架构验收)核验成功和失败路径。运行项目已配置的格式、静态检查、类型检查和测试。
- 涉及 Runtime、MCP 或 Skills 时，按受验版本的[分阶段回归基线](docs/architecture.md#sdk-regression)验证。P1 验证模拟 Runtime 和双 SDK 回环契约，单独联调两条真实模型链路，P2 增加飞书真实对话，P3 起强制双 SDK、MCP 和 Skills 回归。P5 另复验真实链路。
- 检查失败时查明原因，不通过跳过测试、吞掉异常或放宽类型绕过检查。交付时说明验证结果，以及未运行或未通过的检查及其影响。
- 阶段验收按[统一判定规则](docs/roadmap.md#decision)逐项核对，用[验收记录模板](docs/roadmap.md#record)关联脱敏证据。任何必验场景失败或未验证，均不能签收该阶段。
