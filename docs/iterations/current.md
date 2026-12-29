# 当前迭代

## 知识库联调与性能优化

检索模式与调用限制见[知识库设计](../design/knowledge-base.md#agent-检索模式)。

| 编号 | 交付与验收要点 | 优先级 | 直接前置 | 状态 | 交接 |
| --- | --- | --- | --- | --- | --- |
| T11 | 上轮 RAG 联调。使用授权对话模型和测试机器人核对 Playground 与飞书回答、引用和实际送达 | P0 | 无 | 已完成 | 用户已实测并确认 RAG 联调验收通过。 |
| T12 | Agent Loop 增强与前后端联调端到端功能验收（覆盖取消/超时、末步收尾、截断/断流、循环护栏、Schema 校验、上下文压缩、`StepFinished` 及只读 MCP 工具并发） | P0 | 无 | 已完成 | `E2E-01` ~ `E2E-12` 全部通过（含真实飞书机器人 `Alex` + 百炼 + 高德 MCP 多步联调）；验收中修复了 Playground 流结束后历史回载覆盖 `step.metrics` 导致输出上限/压缩徽标与步骤遥测消失的问题，前端 67/67、后端边界与文档校验通过 |
| T13 | 全仓性能与体验评审，验证关键瓶颈与优化方案 | P1 | 无 | 已完成 | [评审报告](../design/performance-review.md)含浏览器复现、隔离原型、指标和回退条件。五项优化按 T14～T18 实施 |
| T14 | Playground 增量历史、即时追问、取消和清理并发保护 | P0 | T13 | 已完成 | 支持即时追问、完整轮次游标和断流确认 |
| T15 | 总览分区渲染、按需加载与轻量查询 | P0 | T13 | 已完成 | 分区重试、轻量摘要、懒加载与静态缓存 |
| T16 | 运行列表游标和按需计数 | P1 | T13 | 已完成 | 可见性回归、游标及精确计数对照通过 |
| T17 | 上下文与工具执行优化 | P1 | T13 | 已完成 | 预算等价、取消、模型准入和工具顺序回归通过 |
| T18 | 知识库检索、进度、预览与飞书接收和送达优化 | P1 | T13 | 已完成 | 真实 pgvector、进度、预览、索引与 [Alex 私聊和跨轮追问](performance-results.md#本机真实配置复验)验证通过 |
| T19 | 真实模型首正文延迟优化与同题对照 | P1 | T17 | 已完成 | 按 Agent 选择低推理强度，区分思考与正文，含供应商拒绝参数的回退与[实测](latency-results.md#模型首正文) |
| T20 | 飞书占位卡发送及关流优化 | P1 | T18 | 已完成 | 连接内预建、私聊并行查询、换代复核与终态去重，[Alex 私聊实测](latency-results.md#飞书私聊)通过 |

## 近期演进摘要

滚动保留最近 5~8 次重要变更，按[协作与知识沉淀规范](../workflow/agent-context.md#近期演进摘要滚动规则)维护。

| 日期 | 变更主题 | 已确立的新事实与查阅入口 |
| --- | --- | --- |
| 2026-12-29 | 模型首正文与飞书发送延迟 | [模型网关](../design/agent-runtime.md#模型网关)支持按 Agent 调低推理强度，[飞书占位卡](../design/channel-feishu.md#占位卡与更新)单槽预建并复核连接。[实测](latency-results.md)覆盖基线、中间版、最终版与关闭选项后的同进程对照 |
| 2026-12-29 | 五项性能优化落地 | [验收报告](performance-results.md)含新旧构建、真实模型、Alex 私聊、数据库与并发对照。关注[会话保护](../business-rules.md#playground-归属)、[模型准入](../design/agent-runtime.md#步数与超时)与 V7 工具计数迁移 |
| 2026-12-29 | 性能与体验评审（基线 `0df7e09`） | [评审与实测](../design/performance-review.md)复现了总览慢请求阻塞和 Playground 回载期间无法追问，验证了上下文预算、运行深分页、历史增量和向量精确检索的隔离原型 |
| 2026-12-28 | CI 第一档升级：补齐测试盲区、并行拆分与测试汇总 | [frontend/package.json](../../frontend/package.json) 与 [Makefile](../../Makefile) 接入前端 `npm test`；新增 [check-pgvector.sh](../../scripts/check-pgvector.sh) 以临时容器运行真实 `KnowledgePostgresTest` 并防静默跳过；新增 [ci-test-summary.mjs](../../scripts/ci-test-summary.mjs) 向 GitHub Step Summary 输出 JUnit 汇总；[ci.yml](../../.github/workflows/ci.yml) 拆分为 `frontend` / `backend` / `pgvector-integration` / `docker-smoke` / `publish` 并行与最小权限流水线 |
| 2026-12-28 | 上下文工程优化与长工具链可靠性修复 | 末步收尾改为保留 `system`/`tools` 前缀 + `tool_choice=none` + 末尾近因提醒（支持 400/422 降级）；新增 [ToolSchemaCompactor](../../src/main/java/com/agentfoundry/mcp/ToolSchemaCompactor.java) 精简发往模型的 MCP Schema（本地校验保留完整 Schema）；历史窗口改为按最近 `N` 轮 `USER` 完整轮次加载修复多步后失忆；[ToolLoopGuard](../../src/main/java/com/agentfoundry/runtime/ToolLoopGuard.java) 区分有进展的异步轮询；网关与 Playground 补齐 Prompt Cache 命中遥测及 Anthropic `cache_control` 断点 |
| 2026-12-27 | Agent Loop 端到端验收与 Playground 遥测保留修复 | 完成 `E2E-01` ~ `E2E-12`（含真实飞书卡片送达与脱敏），修复 [PlaygroundPage](../../frontend/src/pages/PlaygroundPage.tsx) 流结束后回载消息丢失步骤遥测问题，在 [playground-messages.ts](../../frontend/src/utils/playground-messages.ts) 新增 `attachRunTelemetry` 并在切换/清空会话时重置 |
| 2026-12-27 | 只读 MCP 工具并发执行与工具协调器抽取 | MCP 同步捕获 `annotations.readOnlyHint`（默认保守视为非只读），抽取 [ToolExecutionCoordinator](../../src/main/java/com/agentfoundry/runtime/ToolExecutionCoordinator.java) 对同步连续只读 MCP 工具启用虚拟线程并发并按原序归集；详见[步数与超时](../design/agent-runtime.md#步数与超时) |
| 2026-12-27 | Agent Loop 上下文预算、结构化工具裁剪与步骤可观测性 | 透传模型 `contextWindow`（默认 `65536`），新增 [ContextBudgetManager](../../src/main/java/com/agentfoundry/runtime/ContextBudgetManager.java) 实现观测折叠与按轮次预算裁剪，升级 [ToolResultTruncator](../../src/main/java/com/agentfoundry/mcp/ToolResultTruncator.java) 支持 JSON 列表保结构与首尾截断，新增 `StepFinished` 事件；详见[会话与上下文](../design/agent-runtime.md#会话与上下文) |
