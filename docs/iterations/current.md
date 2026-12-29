# 当前迭代

## Agent 执行内核与平台装配解耦

分层与扩展方式见[架构决策 0004](../decisions/0004-runtime-sdk.md)。

| 编号 | 交付与验收要点 | 优先级 | 直接前置 | 状态 | 交接 |
| --- | --- | --- | --- | --- | --- |
| T21 | 按 SDK 契约拆分 runtime、model 与 assembly，迁移调用方、边界检查和回归，在本地现有数据库上启动验收 | P0 | 无 | 待验收 | 分支 `refactor/runtime-sdk-assembly`，保留单 Maven 工程。待用户在本机手动验证普通对话、自动检索与按需工具调用。 |

## 近期演进摘要

滚动保留最近 5~8 次重要变更，按[协作与知识沉淀规范](../workflow/agent-context.md#近期演进摘要滚动规则)维护。

| 日期 | 变更主题 | 已确立的新事实与查阅入口 |
| --- | --- | --- |
| 2026-12-30 | 执行内核与平台装配解耦（`refactor/runtime-sdk-assembly`） | [包级 SDK](../decisions/0004-runtime-sdk.md)通过构造器注入模型，知识和 MCP 在[装配层](../design/agent-runtime.md#装配与执行)转换为消息和工具。会话继续负责排队与持久化。 |
| 2026-12-29 | 模型首正文与飞书发送延迟 | [模型协议适配](../design/agent-runtime.md#模型协议适配)支持按 Agent 调低推理强度，[飞书占位卡](../design/channel-feishu.md#占位卡与更新)单槽预建并复核连接。[实测](latency-results.md)覆盖基线、中间版、最终版与关闭选项后的同进程对照 |
| 2026-12-29 | 五项性能优化落地 | [验收报告](performance-results.md)含新旧构建、真实模型、Alex 私聊、数据库与并发对照。关注[会话保护](../business-rules.md#playground-归属)、[模型准入](../design/agent-runtime.md#步数与超时)与 V7 工具计数迁移 |
| 2026-12-29 | 性能与体验评审（基线 `0df7e09`） | [评审与实测](../design/performance-review.md)复现了总览慢请求阻塞和 Playground 回载期间无法追问，验证了上下文预算、运行深分页、历史增量和向量精确检索的隔离原型 |
| 2026-12-28 | CI 第一档升级：补齐测试盲区、并行拆分与测试汇总 | [frontend/package.json](../../frontend/package.json) 与 [Makefile](../../Makefile) 接入前端 `npm test`；新增 [check-pgvector.sh](../../scripts/check-pgvector.sh) 以临时容器运行真实 `KnowledgePostgresTest` 并防静默跳过；新增 [ci-test-summary.mjs](../../scripts/ci-test-summary.mjs) 向 GitHub Step Summary 输出 JUnit 汇总；[ci.yml](../../.github/workflows/ci.yml) 拆分为 `frontend` / `backend` / `pgvector-integration` / `docker-smoke` / `publish` 并行与最小权限流水线 |
| 2026-12-28 | 上下文工程优化与长工具链可靠性修复 | 末步收尾改为保留 `system`/`tools` 前缀 + `tool_choice=none` + 末尾近因提醒（支持 400/422 降级）；新增 [ToolSchemaCompactor](../../src/main/java/com/agentfoundry/mcp/ToolSchemaCompactor.java) 精简发往模型的 MCP Schema（本地校验保留完整 Schema）；历史窗口改为按最近 `N` 轮 `USER` 完整轮次加载修复多步后失忆；[ToolLoopGuard](../../src/main/java/com/agentfoundry/runtime/internal/ToolLoopGuard.java) 区分有进展的异步轮询；网关与 Playground 补齐 Prompt Cache 命中遥测及 Anthropic `cache_control` 断点 |
| 2026-12-27 | Agent Loop 端到端验收与 Playground 遥测保留修复 | 完成 `E2E-01` ~ `E2E-12`（含真实飞书卡片送达与脱敏），修复 [PlaygroundPage](../../frontend/src/pages/PlaygroundPage.tsx) 流结束后回载消息丢失步骤遥测问题，在 [playground-messages.ts](../../frontend/src/utils/playground-messages.ts) 新增 `attachRunTelemetry` 并在切换/清空会话时重置 |
| 2026-12-27 | 只读 MCP 工具并发执行与工具协调器抽取 | MCP 同步捕获 `annotations.readOnlyHint`（默认保守视为非只读），抽取 [ToolExecutionCoordinator](../../src/main/java/com/agentfoundry/runtime/internal/ToolExecutionCoordinator.java) 对同步连续只读 MCP 工具启用虚拟线程并发并按原序归集；详见[步数与超时](../design/agent-runtime.md#步数与超时) |
