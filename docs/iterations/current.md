# 当前迭代

## 当前任务

| 编号 | 目标 | 优先级 | 前置 | 状态 |
| --- | --- | --- | --- | --- |
| T28 | #277 物流异常基线、脱敏归因和独立验收 | 高 | #274、#275 | 待验收，[历史与离线结果](logistics-baseline.md)已修正异常报告和分页、冲突验收，待小栖复验。真实对照待 Neo 确认预算与条件，保留开放 |
| T29 | #278 同轮详情试验 | 高 | T28 | 待验收，[A 包与回退](logistics-efficiency.md)，待 Neo 手测、小栖独立验收 |
| T30 | #279 精简技能输入试验 | 高 | T28 | 待验收，[B 包与固定回放](logistics-efficiency.md)，待 Neo 手测、小栖独立验收 |

## 近期演进摘要

滚动保留最近 5~8 次重要变更，按[协作与知识沉淀规范](../workflow/agent-context.md#近期演进摘要滚动规则)维护。

| 日期 | 变更主题 | 已确立的新事实与查阅入口 |
| --- | --- | --- |
| 2027-01-02 | 物流调用与输入试验（T29、T30） | [离线候选](logistics-efficiency.md)区分同轮调用、执行重叠、固定轨迹估算和真实收益。B 已按[只读接口复核](logistics-efficiency.md#b-字段复核)修正报告字段映射。 |
| 2027-01-02 | 物流异常测量（T28，`feature/277-run-baseline`） | [脱敏观测](../design/agent-runtime.md#脱敏运行测量)与[历史基线](logistics-baseline.md)区分尝试、步骤与工具批次。[独立验收](../../scripts/logistics-gate.md)核对全量快照，模型只报告命中异常。两次历史样本不可直接对照。 |
| 2026-12-31 | Agent Skills（T25～T27，`main`） | [技能管理与运行流程](../design/skills.md)支持平台共享、Agent 绑定、手动和自动激活、文本资源与 ZIP。迁移见 [V8](../../src/main/resources/db/postgresql/V8__skills.sql)。 |
| 2026-12-30 | MCP 跨轮回放与状态提示（T24，`main`） | [会话历史](../design/agent-runtime.md#会话与上下文)恢复已配对的 MCP 参数与结果，[工具权限](../design/mcp-integration.md#工具权限)按本轮注册表判断并说明不可用原因。 |
| 2026-12-30 | 跨轮对话上下文（T23，`4915e2d`） | 过滤中间正文和推理，按成功状态识别最终回复。MCP 回放策略由 T24 更新。 |
| 2026-12-30 | 配置删除自动解绑（T22，`main`） | [删除规则](../business-rules.md#配置与删除保护)覆盖 MCP、知识库和 Agent。通过[临时数据库测试](../../src/test/java/com/agentfoundry/knowledge/KnowledgePostgresTest.java)核对共享绑定、工具权限和渠道保留。 |
| 2026-12-30 | 执行内核与平台装配解耦（T21，`refactor/runtime-sdk-assembly`） | [包级 SDK](../decisions/0004-runtime-sdk.md)通过构造器注入模型，知识和 MCP 在[装配层](../design/agent-runtime.md#装配与执行)转换为消息和工具。会话继续负责排队与持久化。用户已完成本地手动验收，复核补充了检索摘要写入与凭据脱敏的异常路径测试。 |
| 2026-12-29 | 模型首正文与飞书发送延迟 | [模型协议适配](../design/agent-runtime.md#模型协议适配)支持按 Agent 调低推理强度，[飞书占位卡](../design/channel-feishu.md#占位卡与更新)单槽预建并复核连接。[实测](latency-results.md)覆盖基线、中间版、最终版与关闭选项后的同进程对照 |
