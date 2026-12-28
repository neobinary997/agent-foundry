# 当前迭代

## 知识库联调

检索模式与调用限制见[知识库设计](../design/knowledge-base.md#agent-检索模式)。

| 编号 | 交付与验收要点 | 优先级 | 直接前置 | 状态 | 交接 |
| --- | --- | --- | --- | --- | --- |
| T11 | 上轮 RAG 联调。使用授权对话模型和测试机器人核对 Playground 与飞书回答、引用和实际送达 | P0 | 无 | 已完成 | 用户已实测并确认 RAG 联调验收通过。 |
| T12 | Agent Loop 增强与前后端联调端到端功能验收（覆盖取消/超时、末步收尾、截断/断流、循环护栏、Schema 校验、上下文压缩、`StepFinished` 及只读 MCP 工具并发） | P0 | 无 | 已完成 | `E2E-01` ~ `E2E-12` 全部通过（含真实飞书机器人 `Alex` + 百炼 + 高德 MCP 多步联调）；验收中修复了 Playground 流结束后历史回载覆盖 `step.metrics` 导致输出上限/压缩徽标与步骤遥测消失的问题，前端 67/67、后端边界与文档校验通过 |

## 近期演进摘要

滚动保留最近 5~8 次重要变更，按[协作与知识沉淀规范](../workflow/agent-context.md#近期演进摘要滚动规则)维护。

| 日期 | 变更主题 | 已确立的新事实与查阅入口 |
| --- | --- | --- |
| 2026-12-28 | 上下文工程优化与长工具链可靠性修复 | 末步收尾改为保留 `system`/`tools` 前缀 + `tool_choice=none` + 末尾近因提醒（支持 400/422 降级）；新增 [ToolSchemaCompactor](../../src/main/java/com/agentfoundry/mcp/ToolSchemaCompactor.java) 精简发往模型的 MCP Schema（本地校验保留完整 Schema）；历史窗口改为按最近 `N` 轮 `USER` 完整轮次加载修复多步后失忆；[ToolLoopGuard](../../src/main/java/com/agentfoundry/runtime/ToolLoopGuard.java) 区分有进展的异步轮询；网关与 Playground 补齐 Prompt Cache 命中遥测及 Anthropic `cache_control` 断点 |
| 2026-12-27 | Agent Loop 端到端验收与 Playground 遥测保留修复 | 完成 `E2E-01` ~ `E2E-12`（含真实飞书卡片送达与脱敏），修复 [PlaygroundPage](../../frontend/src/pages/PlaygroundPage.tsx) 流结束后回载消息丢失步骤遥测问题，在 [playground-messages.ts](../../frontend/src/utils/playground-messages.ts) 新增 `attachRunTelemetry` 并在切换/清空会话时重置 |
| 2026-12-27 | 只读 MCP 工具并发执行与工具协调器抽取 | MCP 同步捕获 `annotations.readOnlyHint`（默认保守视为非只读），抽取 [ToolExecutionCoordinator](../../src/main/java/com/agentfoundry/runtime/ToolExecutionCoordinator.java) 对同步连续只读 MCP 工具启用虚拟线程并发并按原序归集；详见[步数与超时](../design/agent-runtime.md#步数与超时) |
| 2026-12-27 | Agent Loop 上下文预算、结构化工具裁剪与步骤可观测性 | 透传模型 `contextWindow`（默认 `65536`），新增 [ContextBudgetManager](../../src/main/java/com/agentfoundry/runtime/ContextBudgetManager.java) 实现观测折叠与按轮次预算裁剪，升级 [ToolResultTruncator](../../src/main/java/com/agentfoundry/mcp/ToolResultTruncator.java) 支持 JSON 列表保结构与首尾截断，新增 `StepFinished` 事件；详见[会话与上下文](../design/agent-runtime.md#会话与上下文) |
| 2026-12-27 | Agent Loop 可靠性与稳定性加固 | 修复工具执行期取消/超时误判与脏落库、收紧单步剩余超时预算并清理 `CancellationToken` 监听；新增末步无工具优雅收尾、流式提前中断与 `max_tokens` 截断检测、[ToolLoopGuard](../../src/main/java/com/agentfoundry/runtime/ToolLoopGuard.java) 循环护栏及 [ToolArgumentValidator](../../src/main/java/com/agentfoundry/mcp/ToolArgumentValidator.java) 参数 Schema 前置校验，详见[运行时设计](../design/agent-runtime.md#步数与超时) |
| 2026-12-27 | 后端按限界上下文竖切重构（`refactor/channel-session-decoupling`） | 完成全后端按业务域竖切、包级私有 `@Mapper`、单域 SQL、SPI/事件解耦及 `runtime`/`playground` 脱离持久化；详见[架构决策 0003](../decisions/0003-bounded-context-modular-monolith.md)、[代码地图](../code-map.md)与[架构边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) |
| 2026-12-27 | Agent 协作与知识沉淀规范（`refactor/channel-session-decoupling`） | 建立四层上下文模型、[CLAUDE.md](../../CLAUDE.md) 入口与 `session-handoff` 技能；新增[代码地图](../code-map.md)、[协作规范](../workflow/agent-context.md)与[文档完整性测试](../../src/test/java/com/agentfoundry/DocumentationIntegrityTest.java) |
| 2026-12-27 | 渠道与会话层接口解耦（`0150743`） | 抽离 [MessageDispatcher](../../src/main/java/com/agentfoundry/session/MessageDispatcher.java)、[PlaygroundRunCanceller](../../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java)、[DispatchHandle](../../src/main/java/com/agentfoundry/session/DispatchHandle.java) 与 [KeyedSerialExecutor](../../src/main/java/com/agentfoundry/common/concurrent/KeyedSerialExecutor.java)；[ChannelEventBridge](../../src/main/java/com/agentfoundry/channel/ChannelEventBridge.java) 统一脱敏，`channel.feishu` 仅依赖 `channel` 契约，由[架构边界测试](../../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java)守护 |
| 2026-12-27 | 支持取消在途模型测试与 MCP 同步（`ec5e540`） | 新增 [OperationRegistry](../../src/main/java/com/agentfoundry/operation/OperationRegistry.java) 与 [OperationAdminController](../../src/main/java/com/agentfoundry/operation/OperationAdminController.java)，前端支持中止进行中的模型连接测试与 MCP 工具同步 |
