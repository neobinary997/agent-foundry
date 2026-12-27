# 当前迭代

## 知识库联调

检索模式与调用限制见[知识库设计](../design/knowledge-base.md#agent-检索模式)。

| 编号 | 交付与验收要点 | 优先级 | 直接前置 | 状态 | 交接 |
| --- | --- | --- | --- | --- | --- |
| T11 | 上轮 RAG 联调。使用授权对话模型和测试机器人核对 Playground 与飞书回答、引用和实际送达 | P0 | 无 | 待验收 | 本地升级、备份恢复、真实向量模型和模拟对话已通过。两种检索模式已在隔离环境验证，工具检索已覆盖模拟飞书群聊与 Playground。剩余见[部署检查清单](../deployment.md#开放入口前的检查) |
| T12 | Agent Loop 增强与前后端联调端到端功能验收（覆盖取消/超时、末步收尾、截断/断流、循环护栏、Schema 校验、上下文压缩、`StepFinished` 及只读 MCP 工具并发） | P0 | 无 | 待验收 | 前后端实现与单测已就绪（后端 135/135、前端 66/66 及 `tsc/vite build` 通过），请按[端到端验收标准](agent-loop-e2e-acceptance.md)逐项执行 `E2E-01` ~ `E2E-12` 并回报结果 |

## 近期演进摘要

滚动保留最近 5~8 次重要变更，按[协作与知识沉淀规范](../workflow/agent-context.md#近期演进摘要滚动规则)维护。

| 日期 | 变更主题 | 已确立的新事实与查阅入口 |
| --- | --- | --- |
| 2026-12-27 | 只读 MCP 工具并发执行与工具协调器抽取 | MCP 同步捕获 `annotations.readOnlyHint`（默认保守视为非只读），抽取 [ToolExecutionCoordinator](../../src/main/java/com/agentfoundry/runtime/ToolExecutionCoordinator.java) 对同步连续只读 MCP 工具启用虚拟线程并发并按原序归集；详见[步数与超时](../design/agent-runtime.md#步数与超时) |
| 2026-12-27 | Agent Loop 上下文预算、结构化工具裁剪与步骤可观测性 | 透传模型 `contextWindow`（默认 `65536`），新增 [ContextBudgetManager](../../src/main/java/com/agentfoundry/runtime/ContextBudgetManager.java) 实现观测折叠与按轮次预算裁剪，升级 [ToolResultTruncator](../../src/main/java/com/agentfoundry/mcp/ToolResultTruncator.java) 支持 JSON 列表保结构与首尾截断，新增 `StepFinished` 事件；详见[会话与上下文](../design/agent-runtime.md#会话与上下文) |
| 2026-12-27 | Agent Loop 可靠性与稳定性加固 | 修复工具执行期取消/超时误判与脏落库、收紧单步剩余超时预算并清理 `CancellationToken` 监听；新增末步无工具优雅收尾、流式提前中断与 `max_tokens` 截断检测、[ToolLoopGuard](../../src/main/java/com/agentfoundry/runtime/ToolLoopGuard.java) 循环护栏及 [ToolArgumentValidator](../../src/main/java/com/agentfoundry/mcp/ToolArgumentValidator.java) 参数 Schema 前置校验，详见[运行时设计](../design/agent-runtime.md#步数与超时) |
| 2026-12-27 | 后端按限界上下文竖切重构（`refactor/channel-session-decoupling`） | 完成全后端按业务域竖切、包级私有 `@Mapper`、单域 SQL、SPI/事件解耦及 `runtime`/`playground` 脱离持久化；详见[架构决策 0003](../decisions/0003-bounded-context-modular-monolith.md)、[代码地图](../code-map.md)与[架构边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) |
| 2026-12-27 | Agent 协作与知识沉淀规范（`refactor/channel-session-decoupling`） | 建立四层上下文模型、[CLAUDE.md](../../CLAUDE.md) 入口与 `session-handoff` 技能；新增[代码地图](../code-map.md)、[协作规范](../workflow/agent-context.md)与[文档完整性测试](../../src/test/java/com/agentfoundry/DocumentationIntegrityTest.java) |
| 2026-12-27 | 渠道与会话层接口解耦（`0150743`） | 抽离 [MessageDispatcher](../../src/main/java/com/agentfoundry/session/MessageDispatcher.java)、[PlaygroundRunCanceller](../../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java)、[DispatchHandle](../../src/main/java/com/agentfoundry/session/DispatchHandle.java) 与 [KeyedSerialExecutor](../../src/main/java/com/agentfoundry/common/concurrent/KeyedSerialExecutor.java)；[ChannelEventBridge](../../src/main/java/com/agentfoundry/channel/ChannelEventBridge.java) 统一脱敏，`channel.feishu` 仅依赖 `channel` 契约，由[架构边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java)守护 |
| 2026-12-27 | 支持取消在途模型测试与 MCP 同步（`ec5e540`） | 新增 [OperationRegistry](../../src/main/java/com/agentfoundry/operation/OperationRegistry.java) 与 [OperationAdminController](../../src/main/java/com/agentfoundry/operation/OperationAdminController.java)，前端支持中止进行中的模型连接测试与 MCP 工具同步 |
| 2026-12-27 | 控制台前端重设计与实时渠道状态（`7da097f`） | 重构控制台视觉与布局，新增[总览页](../../frontend/src/pages/OverviewPage.tsx)、[命令面板](../../frontend/src/components/command-palette.tsx)与 [Toast](../../frontend/src/components/saas-ui/toast.tsx)，详见[前端代码地图](../code-map.md#前端结构索引) |
