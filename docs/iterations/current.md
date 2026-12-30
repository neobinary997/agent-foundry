# 当前迭代

## 当前任务

暂无进行中或待验收任务。

## 近期演进摘要

滚动保留最近 5~8 次重要变更，按[协作与知识沉淀规范](../workflow/agent-context.md#近期演进摘要滚动规则)维护。

| 日期 | 变更主题 | 已确立的新事实与查阅入口 |
| --- | --- | --- |
| 2026-12-30 | MCP 跨轮回放与状态提示（T24，`main`） | [会话历史](../design/agent-runtime.md#会话与上下文)恢复已配对的 MCP 参数与结果，[工具权限](../design/mcp-integration.md#工具权限)按本轮注册表判断并说明不可用原因。 |
| 2026-12-30 | 跨轮对话上下文（T23，`4915e2d`） | 过滤中间正文和推理，按成功状态识别最终回复。MCP 回放策略由 T24 更新。 |
| 2026-12-30 | 配置删除自动解绑（T22，`main`） | [删除规则](../business-rules.md#配置与删除保护)覆盖 MCP、知识库和 Agent。通过[临时数据库测试](../../src/test/java/com/agentfoundry/knowledge/KnowledgePostgresTest.java)核对共享绑定、工具权限和渠道保留。 |
| 2026-12-30 | 执行内核与平台装配解耦（T21，`refactor/runtime-sdk-assembly`） | [包级 SDK](../decisions/0004-runtime-sdk.md)通过构造器注入模型，知识和 MCP 在[装配层](../design/agent-runtime.md#装配与执行)转换为消息和工具。会话继续负责排队与持久化。用户已完成本地手动验收，复核补充了检索摘要写入与凭据脱敏的异常路径测试。 |
| 2026-12-29 | 模型首正文与飞书发送延迟 | [模型协议适配](../design/agent-runtime.md#模型协议适配)支持按 Agent 调低推理强度，[飞书占位卡](../design/channel-feishu.md#占位卡与更新)单槽预建并复核连接。[实测](latency-results.md)覆盖基线、中间版、最终版与关闭选项后的同进程对照 |
| 2026-12-29 | 五项性能优化落地 | [验收报告](performance-results.md)含新旧构建、真实模型、Alex 私聊、数据库与并发对照。关注[会话保护](../business-rules.md#playground-归属)、[模型准入](../design/agent-runtime.md#步数与超时)与 V7 工具计数迁移 |
| 2026-12-29 | 性能与体验评审（基线 `0df7e09`） | [评审与实测](../design/performance-review.md)复现了总览慢请求阻塞和 Playground 回载期间无法追问，验证了上下文预算、运行深分页、历史增量和向量精确检索的隔离原型 |
| 2026-12-28 | CI 第一档升级：补齐测试盲区、并行拆分与测试汇总 | [frontend/package.json](../../frontend/package.json) 与 [Makefile](../../Makefile) 接入前端 `npm test`；新增 [check-pgvector.sh](../../scripts/check-pgvector.sh) 以临时容器运行真实 `KnowledgePostgresTest` 并防静默跳过；新增 [ci-test-summary.mjs](../../scripts/ci-test-summary.mjs) 向 GitHub Step Summary 输出 JUnit 汇总；[ci.yml](../../.github/workflows/ci.yml) 拆分为 `frontend` / `backend` / `pgvector-integration` / `docker-smoke` / `publish` 并行与最小权限流水线 |
