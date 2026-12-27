# Agent Loop 增强与前后端联调端到端验收标准

本文档面向负责执行端到端（E2E）功能验收的 Agent，覆盖近期 Agent Loop 可靠性修复、上下文预算工程、结构化工具结果裁剪、只读 MCP 工具并发以及配套控制台前端展示的完整功能与边界条件验证。

关联设计说明见[会话调度与 Agent 执行](../design/agent-runtime.md)与[远程 MCP 与工具权限](../design/mcp-integration.md)。

---

## 1. 验收范围与前置环境

### 1.1 被测能力清单

| 编号 | 能力主题 | 涉及端 |
| --- | --- | --- |
| A | 工具执行期取消、总超时与剩余时间预算传递 | 后端运行时、网关、MCP、Playground 停止生成 |
| B | 末步无工具优雅收尾与超步数熔断 | 后端运行时、Playground 展示、运行记录 |
| C | `finishReason` 截断检测与 SSE 流式提前中断防护 | 网关（OpenAI/Anthropic）、运行时、Playground 展示 |
| D | 重复工具调用循环护栏 + MCP 工具参数 Schema 前置校验 | 运行时、MCP 路由、Playground 工具卡片 |
| E | 上下文窗口预算管理（观测折叠、历史轮次裁剪、紧急收缩） | `llm` → `session` → `runtime`、Playground 压缩徽标与步骤遥测 |
| F | 结构化工具结果裁剪（JSON 列表保结构、长文本首尾保留） | MCP 截断器、Playground 工具结果预览与运行记录 |
| G | `StepFinished` 步骤遥测事件与外部渠道脱敏边界 | 运行时、Playground 前端、飞书渠道桥接 |
| H | MCP `readOnlyHint` 同步回显与同一步只读工具并行执行 | MCP 管理页、Agent 编辑页、工具执行协调器、Playground |

### 1.2 测试环境准备建议

- **应用实例**：按[本地运行说明](../../README.md#本地运行)启动完整前后端（PostgreSQL + pgvector + Spring Boot + 构建后的前端静态资源，或开发模式前后端联调），确保登录控制台管理员账号。
- **可控 Mock 依赖（强烈推荐）**：为了稳定复现边界条件（如 `finish_reason=length`、SSE 断流、慢工具超时、并发计时、`readOnlyHint`、畸形工具参数、上下文窗口触发），建议启动轻量本地 HTTP Mock 服务分别充当：
  1. **Mock OpenAI / Anthropic LLM 服务**：可按请求序号或关键词脚本化返回普通回答、多工具调用、`length`/`max_tokens` 截断、缺少 `[DONE]`/`message_stop` 的断流、429/503 可重试错误等；
  2. **Mock Streamable HTTP MCP 服务**：提供带 `annotations.readOnlyHint = true` 的只读查询工具（如 `read_order`、`read_stock`，支持可配置延迟与超大 JSON 数组/日志返回）、不带 `readOnlyHint` 或 `readOnlyHint = false` 的写工具（如 `update_order`），以及带 `required`、`additionalProperties: false`、字段类型的严格 `inputSchema`。
- **数据观察入口**：控制台页面（模型管理、MCP 工具服务、Agent 管理、Playground、运行记录详情）+ PostgreSQL 表 `agent_run`、`chat_message`（或通过管理端 API 核对）。

---

## 2. 端到端功能验收用例

### E2E-01：工具执行期间用户取消（含末步边界）

- **目标**：验证工具调用进行中触发停止生成时，后端立即终止，不落库“工具调用已取消”的脏 `TOOL` 消息，且不会误判为 `MAX_STEPS_EXCEEDED`。
- **前置条件**：
  - Agent 配置 `maxSteps = 2`，绑定一个响应耗时 ≥ 3 秒的 MCP 工具；
  - 进入 Playground，选择该 Agent 创建新会话。
- **操作步骤**：
  1. 发送消息触发第 1 步调用慢工具；
  2. 在界面出现工具「调用中」状态后，立即点击「停止生成」。
- **预期结果**：
  - Playground 停止流式输出并提示停止状态；
  - 刷新该会话历史并打开对应运行记录详情（`agent_run`）：
    - Run 终态为 `FAILED`，**不是** `MAX_STEPS_EXCEEDED`；
    - `chat_message` 中**不存在**内容为“工具调用已取消”的 `TOOL` 记录；
    - 不会继续发起第 2 步模型请求；
  - 在同一会话紧接着发送下一条正常消息，模型对话可正常恢复（历史加载器自动跳过上一轮不完整的 `ASSISTANT(tool_calls)`，不会触发厂商 400 协议错误）。

### E2E-02：总超时与单步剩余预算传递

- **目标**：验证总超时严格终止 Run，且后续步骤的模型请求超时预算随已耗时收紧。
- **前置条件**：Agent 配置 `runTimeoutSeconds = 10`（允许最小值），模型厂商超时 `timeoutSeconds = 60`。
- **操作步骤**：
  1. 场景 A（单步阻塞超时）：第 1 步模型或工具阻塞超过 12 秒；
  2. 场景 B（多步累计超时）：第 1 步工具耗时 4 秒，第 2 步模型阻塞超过 8 秒。
- **预期结果**：
  - 两种场景均在约 10 秒左右结束，Playground 展示超时提示；
  - `agent_run.status = TIMEOUT`，错误原因提示超时；
  - 若检查后端日志或 Mock LLM 服务端，总耗时不超过 `runTimeoutSeconds` 加少量缓冲，不会拖满 60 秒。

### E2E-03：末步无工具优雅收尾 vs 超步数熔断

- **目标**：验证到达 `maxSteps` 时不再下发工具定义并提示模型总结收尾；若模型顽固返回工具调用，则不执行末步工具并熔断。
- **前置条件**：Agent 配置 `maxSteps = 2`，绑定 1 个 MCP 工具。
- **操作步骤**：
  1. **正向优雅收尾**：Mock LLM 第 1 步调用 MCP 工具；核对第 2 步收到的请求体中 `tools` 为空（或未下发）且 `system` 包含末步总结提示，Mock LLM 返回总结正文；
  2. **顽固模型熔断**：Mock LLM 忽略空 `tools`，第 1 步和第 2 步均强行返回工具调用。
- **预期结果**：
  - 正向场景：Playground 正常输出总结回答，Run 状态为 `COMPLETED`，`stepsCount = 2`，`toolCallsCount = 1`；
  - 熔断场景：Run 状态为 `MAX_STEPS_EXCEEDED`，Playground 展示步数上限提示；**关键边界**：Mock MCP 服务端**仅收到 1 次工具调用**（第 2 步未执行），`agent_run.tool_calls_count = 1`。

### E2E-04：输出长度截断（`length` / `max_tokens`）处理

- **目标**：验证正文截断可见提示与前端徽标，以及工具参数截断时拒绝执行工具。
- **操作步骤**：
  1. **正文截断**：Mock OpenAI 返回 `finish_reason = "length"`（或 Mock Anthropic 返回 `stop_reason = "max_tokens"`）且无工具调用；
  2. **工具参数截断**：Mock LLM 返回非空 `tool_calls`（参数为半截 JSON）且 `finish_reason = "length"` / `"max_tokens"`。
- **预期结果**：
  - 正文截断：Run 状态为 `COMPLETED`，流式正文末尾与落库消息均附带「回复已达到单次最大输出长度限制，内容可能不完整」提示；Playground 助手回复头部展示「**已达输出上限**」徽标；
  - 工具参数截断：Run 状态为 `FAILED`（错误码 `LLM_ERROR`），Playground 展示工具调用参数被截断的错误提示；Mock MCP **收到 0 次调用**，`chat_message` 中无畸形 `tool_calls` 残留。

### E2E-05：SSE 流式提前中断（无结束标记且无 `finish_reason`）

- **目标**：验证上游连接半路断开时不会误标为成功。
- **操作步骤**：
  1. **首字节前断流**：Mock LLM 第 1 次请求直接返回空 SSE 流并关闭（无 `[DONE]` / `message_stop`、无 `finish_reason`），第 2 次返回正常完整回答；
  2. **已输出半截正文后断流**：Mock LLM 吐出 1 个 `text_delta` 后立刻关闭连接（无 `[DONE]` / `message_stop`、无 `finish_reason`）；
  3. **兼容边界**：Mock OpenAI 返回了 `finish_reason = "stop"` 后直接关闭连接（无 `[DONE]`）。
- **预期结果**：
  - 场景 1：后端自动重试成功，Playground 正常拿到第 2 次完整回复，`status = COMPLETED`；
  - 场景 2：后端**不重试**（不重复吐已输出的字），Run 以 `FAILED` 结束，Playground 展示错误提示，**不会**标为 `COMPLETED`；
  - 场景 3：正常完成，Run 为 `COMPLETED`。

### E2E-06：重复调用循环护栏（`ToolLoopGuard`）

- **目标**：验证同参数重复调用与单工具连续失败时，护栏拦截远端执行并引导模型自恢复。
- **前置条件**：Agent `maxSteps = 6`，绑定 1 个 MCP 工具。
- **操作步骤**：
  1. **同参数重复拦截（含 JSON 键序归一）**：Mock LLM 第 1 步传 `{"a":1,"b":2}`，第 2 步传 `{"b":2,"a":1}`，第 3 步传 `{"a":1,"b":2}`，第 4 步根据纠偏提示输出最终回答；
  2. **连续失败熔断**：Mock MCP 连续返回错误，Mock LLM 第 1～4 步用不同参数（`id=1,2,3,4`）反复调用同一工具，第 5 步输出最终回答。
- **预期结果**：
  - 场景 1：Mock MCP 仅实际执行 **2 次**；第 3 步工具卡片显示失败状态与「检测到同一工具以相同参数重复调用多次，已跳过执行」提示；第 4 步正常完成，`agent_run.tool_calls_count = 2`；
  - 场景 2：Mock MCP 仅实际执行 **3 次**；第 4 步被护栏拦截并返回「该工具已连续多次调用失败」提示；第 5 步正常完成，`agent_run.tool_calls_count = 3`。

### E2E-07：MCP 工具参数 Schema 前置校验

- **目标**：验证非法参数在发往远端 MCP 前被快速拦截并给出明确纠偏提示。
- **前置条件**：Mock MCP 工具 `get_order` 定义 `required: ["orderId"]`、`additionalProperties: false`、`properties: { orderId: string, limit: integer }`。
- **操作步骤**：通过 Mock LLM 依次发出以下错误参数调用，然后下一步修正为合法参数 `{"orderId":"A1","limit":10}`：
  - 非法 JSON：`{bad`
  - 非对象 JSON：`[1, 2]`
  - 缺必填字段：`{}`
  - 未定义字段：`{"orderId":"A1","extra":1}`
  - 类型不匹配：`{"orderId":"A1","limit":"ten"}`
- **预期结果**：
  - 5 种非法调用均**未触发** Mock MCP 服务端网络请求；
  - 工具错误信息分别准确指出 JSON 格式错误 / 需为对象 / 缺少 `orderId` / 未定义 `extra` / `limit` 类型不匹配；
  - 修正后的合法调用成功命中 Mock MCP 并完成回答。

### E2E-08：上下文窗口预算管理与前后端一致展示

- **目标**：验证模型 `contextWindow` 生效（含未配置时默认 `65536`）、三阶段渐进裁剪、不篡改数据库历史、以及前端压缩徽标展示。
- **前置条件**：
  - 在模型管理页创建一个测试对话模型，设置较小 `contextWindow = 2048`、`maxOutputTokens = 256`（便于快速触发阈值）；另准备一个数据库中 `context_window IS NULL` 的模型验证默认 `65536` 不异常；
  - Agent `maxSteps = 5`、`toolResultMaxChars = 8000`。
- **操作步骤**：
  1. **安全线内（Prompt Cache 友好）**：发送短消息并执行 1 步短工具返回，观察不触发压缩；
  2. **Stage 1（观测折叠）**：第 1 步工具返回 ~3500 字符大文本，第 2 步工具返回 ~1200 字符文本，观察第 3 步发给 Mock LLM 的请求体；
  3. **Stage 2（历史轮次淘汰）**：在同一会话先积累 3 轮较长对话，再发第 4 轮新问题，观察发给 Mock LLM 的历史消息；
  4. **Stage 3（紧急收缩）**：单步工具返回远超 2048 token 的超大文本，观察下一步请求体不会撑爆窗口。
- **预期结果**：
  - 场景 1：Playground **不显示**「已压缩上下文」徽标，SSE `step_finished.contextCompacted = false`；
  - 场景 2：第 3 步发给 LLM 的请求中，第 1 步工具内容已被折叠为含预览的占位文本（保留 `tool_call_id` 配对），**第 2 步最新工具输出保持完整原文**；Playground 顶部栏与助手气泡头部均出现「**已压缩上下文**」徽标，第 3 步遥测栏显示「**上下文已折叠**」；
  - 场景 3：发给 LLM 的请求从最早的完整 `USER` 轮次开始淘汰，不产生孤立 `TOOL` 消息，且当前轮 `USER` 问题完整保留；
  - 场景 4：超大当前步工具输出保留首尾并附带紧急压缩标记；
  - **关键数据一致性**：刷新 Playground 页面或查看运行记录详情与 `chat_message` 表，第 1 步工具的**完整原始返回仍完好保存**，未被折叠占位覆盖。

### E2E-09：结构化工具结果裁剪（JSON 列表 & 长文本首尾）

- **目标**：验证 `ToolResultTruncator` 对 JSON 列表保结构、对长文本保首尾。
- **前置条件**：Agent `toolResultMaxChars = 500`（最小值）。
- **操作步骤**：
  1. Mock MCP 返回包含 50 条对象的顶层 JSON 数组（总长 > 2000 字符）；
  2. Mock MCP 返回 `{"code":0,"total":50,"data":[...50条...]}`；
  3. Mock MCP 返回 2000 字符的纯文本日志（开头含 `LOG_START`，末尾含 `ROOT_CAUSE_END`）。
- **预期结果**：
  - 场景 1：落库与传给模型的结果为**合法可解析 JSON**，长度 ≤ 500，包含 `_truncated: true`、`_totalItems: 50`、`_shownItems > 0` 及完整前若干条 `items`；
  - 场景 2：结果为**合法 JSON**，保留 `code: 0`、`total: 50`、`_truncatedField: "data"` 与完整截断后的 `data` 数组；
  - 场景 3：结果同时保留开头 `LOG_START` 与末尾 `ROOT_CAUSE_END`，中间含「省略中间 N 字符，保留首尾内容」提示；无乱码或损坏的 Emoji 代理对。

### E2E-10：`StepFinished` 步骤遥测与外部渠道脱敏

- **目标**：验证 Playground 实时展示每步遥测，而飞书等外部渠道严格过滤内部遥测与工具载荷。
- **操作步骤**：
  1. 在 Playground 执行 2 步以上含工具调用的对话，抓取 `/api/playground/chat/stream` SSE 事件流并核对界面；
  2. 通过飞书渠道（或渠道事件桥接联调）触发同类多步工具对话。
- **预期结果**：
  - Playground SSE 流中每步结束均有 `event: step_finished`，包含 `step`、`finishReason`、`promptTokens`、`completionTokens`、`durationMs`、`toolCallsCount`、`contextCompacted`；
  - Playground 助手气泡内每步下方展示 `第 N 步 · XX ms · Tokens P/C`；
  - 飞书卡片仅展示正文与安全工具名进度，**绝对不出现**步骤耗时、Token、思考过程、压缩提示或工具入参/返回载荷。

### E2E-11：MCP `readOnlyHint` 同步与前端管理界面回显

- **目标**：验证 MCP 工具同步正确持久化 `readOnlyHint`，且前端两处工具展示页面一致呈现「只读」标签。
- **操作步骤**：
  1. 在「MCP 工具服务」页配置 Mock MCP（含 `read_order` 声明 `annotations.readOnlyHint = true`、`update_order` 声明 `false`、`legacy_tool` 不含 `annotations`）；
  2. 点击「工具列表与同步」→「测试连接并同步工具」；
  3. 前往「Agent 管理」页编辑/新建 Agent，勾选该 MCP 服务展开工具白名单。
- **预期结果**：
  - MCP 同步结果与刷新后的缓存列表中，仅 `read_order` 展示绿色「**只读**」徽标，`update_order` 与 `legacy_tool` 不展示；
  - Agent 编辑页 MCP 工具白名单中，`read_order` 芯片附带「**只读**」提示，悬停可见并发说明；其余工具不显示；
  - 未重新同步的存量旧缓存数据（不含 `readOnlyHint` 字段）页面正常加载不报错，默认按非只读处理。

### E2E-12：同一步只读 MCP 工具并发执行与原序归集

- **目标**：验证连续只读工具真并发提速、写工具保持串行、结果严格按原序落库展示、并发中途取消不落库脏数据。
- **前置条件**：Mock MCP 中 `read_a`、`read_b` 均声明 `readOnlyHint = true`（`read_a` 延迟 1500ms，`read_b` 延迟 500ms）；`write_a`、`write_b` 为非只读（各延迟 600ms）。
- **操作步骤**：
  1. **纯只读并发**：Mock LLM 第 1 步同时请求 `[read_a, read_b]`；
  2. **混合顺序**：Mock LLM 第 1 步请求 `[read_a, read_b, write_a]`；
  3. **写工具串行**：Mock LLM 第 1 步请求 `[write_a, write_b]`；
  4. **同一步并发重复拦截**：Mock LLM 第 1 步同时请求 3 次完全相同的 `read_a({"id":1})`；
  5. **并发中途取消**：触发 `[read_a, read_b]` 后 300ms 内点击「停止生成」。
- **预期结果**：
  - 场景 1：两个工具在 Mock 服务端**重叠执行**，单步工具总耗时约 1.5s（显著小于 2.0s）；Playground 界面先同时显示两个工具「调用中」，完成后界面、发往第 2 步 LLM 的 `tool_result` 以及 `chat_message` **均严格按 `[read_a, read_b]` 原顺序排列**（即使 `read_b` 先返回）；
  - 场景 2：`read_a` 与 `read_b` 并发完成且归集后，再串行执行 `write_a`；
  - 场景 3：`write_a` 完全结束后才开始执行 `write_b`，总耗时 ≥ 1.2s；
  - 场景 4：Mock MCP 仅收到 2 次请求，第 3 个调用被 `ToolLoopGuard` 拦截并按原序配对返回错误提示；
  - 场景 5：Run 终态为 `FAILED`（取消），`chat_message` 不残留“工具调用已取消”记录。

---

## 3. 验收通过门槛与回报格式

### 通过门槛

- 上述 `E2E-01` ~ `E2E-12` 全部通过，无控制台 JS 未捕获异常、无后端未预期 500 错误、无脏数据落库；
- 涉及页面直接刷新与切会话切换均无状态残留（例如切换会话后「已压缩上下文」徽标正确清空）。

### 验收 Agent 回报建议格式

请按如下表格输出验收结论，失败项附带复现步骤、请求/SSE 片段、截图或日志摘要：

```markdown
| 用例编号 | 结果（PASS / FAIL / BLOCKED） | 关键观测证据（耗时、Run 状态、UI/DB 核对） | 问题与备注 |
| --- | --- | --- | --- |
| E2E-01 | ... | ... | ... |
```
