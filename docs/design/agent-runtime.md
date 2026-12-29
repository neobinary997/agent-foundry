# 会话调度与 Agent 执行

## 会话与上下文

[同一会话](../business-rules.md#消息触发与会话隔离)通过 [MessageDispatcher](../../src/main/java/com/agentfoundry/session/MessageDispatcher.java) 入队并由 `session` 内部生成与校验会话键，按入队顺序串行执行，不同会话可以并发。[执行队列](../../src/main/java/com/agentfoundry/common/concurrent/InMemoryKeyedSerialExecutor.java)（由 [SessionConfiguration](../../src/main/java/com/agentfoundry/session/SessionConfiguration.java) 独立装配）满时直接失败。上轮结束后、本轮用户消息写入前加载历史，避免遗漏上轮回答或重复本轮输入。

[历史窗口](../../src/main/java/com/agentfoundry/session/SessionContextLoader.java)按最近 `N` 轮用户消息加载历史（附安全行数上限），避免多步工具调用后按原始行数截断导致下一轮丢失整段上下文；从首条用户消息开始回放，排除[内置检索调用及其结果](knowledge-base.md#历史与运行记录)。同一步的 MCP 结果齐全时保留整组，缺失时只保留非空的助手正文。跳过孤立的工具结果。

单次 Run 内通过[上下文预算管理](../../src/main/java/com/agentfoundry/runtime/ContextBudgetManager.java)按模型 `contextWindow`（未配置时默认 `65536`）控制发往模型的请求视图（不改写落库历史）：在预算软阈值内保持前缀不变以利于缓存命中；超阈值后依次折叠较早步骤的工具输出、按完整轮次淘汰最早历史、必要时对超长当步输出做紧急收缩，并结合上一步真实 `promptTokens` 校准估算。每步完成发出 `StepFinished` 事件记录耗时、Token、Prompt Cache 命中数与压缩状态。

预算计算保留初次估算值。历史超出阈值后按消息更新折叠前后的原始成本差额，整轮移除后再按原规则校准。工具组、末步提醒和最终紧急收缩沿用同一预算与保护规则。

## Playground 历史与运行记录

- [会话存储](../../src/main/java/com/agentfoundry/session/DefaultPlaygroundSessionStore.java)在同一快照中先找用户消息边界，再取完整窗口。`beforeId` 必须是本人可见的用户消息，`afterId` 可指向尚未结束的轮次。游标失效时返回最新窗口并标记 `reset`。写入与清理按[会话归属](../business-rules.md#playground-归属)处理。
- 首次发送由服务端创建会话，`session_info` 先于执行事件。`run_started` 携带同会话排队时间，自动检索开始时发出 `retrieval_started`。收到成功终态后即可追问，前端按 Run 和消息 ID 合并[增量历史](../../frontend/src/hooks/use-playground-history.ts)，保留步骤遥测。停止和断流时通过已知 Run 查询结果，未确认时可重试。
- [运行列表](../../src/main/java/com/agentfoundry/session/AgentRunAdminService.java)连续翻页使用上一页末条 ID，原页码链接仍可打开。筛选变化会重置游标。独立计数与取页复用相同可见性规则，数据变化时两次请求可能观察到不同快照。
- 单实例启动时，[运行登记](../../src/main/java/com/agentfoundry/session/RunRegistration.java)将上次中断的排队或执行任务标记为失败。不会自动重放外部工具或卡片。切换版本时先停止旧实例。

## 步数与超时

每轮推理计一步，包括最终回答。模型重试和同轮工具调用不额外计步；同一步内连续的只读 MCP 工具（声明 `readOnlyHint = true`）由[工具执行协调器](../../src/main/java/com/agentfoundry/runtime/ToolExecutionCoordinator.java)限量并发执行，完成事件按实际完成顺序发送，消息按原调用顺序回填，写操作、未声明只读的工具及内置 `knowledge_search` 保持串行。到达最后一步时默认保留系统提示词与工具列表前缀以延续 Prompt Cache，同时显式下发 `tool_choice = none` 并在请求视图末尾追加不落库的收尾提醒（厂商拒收 `tool_choice = none` 时自动降级为省略工具列表）；若模型仍返回工具调用，不再执行工具，直接以 `MAX_STEPS_EXCEEDED` 结束。单次 Run 内对同参数重复调用和单工具连续失败启用[循环护栏](../../src/main/java/com/agentfoundry/runtime/ToolLoopGuard.java)，跳过无效重调并回填纠偏提示；若同参非报错调用的输出持续有实质推进（如异步状态轮询），放宽至进展上限，避免误杀合法轮询。

总超时从进入[执行器](../../src/main/java/com/agentfoundry/runtime/NativeAgentExecutor.java)起算，包含[知识库检索](knowledge-base.md#agent-检索模式)，进入执行器前的会话排队和上下文准备单独统计。[模型准入](../../src/main/java/com/agentfoundry/runtime/ModelAdmission.java)按端点限制并发和等待数量，等待算入 Run 时限。排队已满会立即提示，获取名额后按剩余时间设置请求超时。单次工具超时按[工具失败](mcp-integration.md#失败与截断)处理，总超时或用户取消立即终止 Run，不落库已取消的工具结果。

## 模型网关

[网关](../../src/main/java/com/agentfoundry/gateway/)负责协议转换、错误脱敏和取消，不自行重放请求。模型配置、凭据与维度由调用方校验。SSE 分片、工具参数拼接和批量向量顺序见[协议测试](../../src/test/java/com/agentfoundry/gateway/)。

- 在 [Agent 编辑页](../../frontend/src/pages/AgentsPage.tsx)按 Agent 选择「低推理强度」。默认沿用供应商策略，只有标记支持推理的 OpenAI 兼容模型可选。切换模型后需重新选择。保存沿用 [运行时配置](../../src/main/java/com/agentfoundry/agent/NativeRuntimeConfig.java)，Playground 和渠道共用，作用于该 Agent 的所有推理步骤。低强度可能损失复杂任务质量，启用前应验证模型和工作负载。百炼 GLM-5.4 支持 [`reasoning_effort=low`](https://help.aliyun.com/zh/model-studio/glm)，仍可产生思考片段。
- 仅在无流式输出、未取消且服务端以 400 或 422 明确拒绝 `reasoning_effort` 时，执行器可在剩余重试和时间预算内移除参数，同一 Run 后续步骤沿用供应商默认值。思考与正文首个非空白片段分别记 DEBUG 耗时，从本步骤请求准入前起算，包含等待与重试。用户侧测量另见[实测报告](../iterations/latency-results.md)。
- [厂商地址](../../src/main/java/com/agentfoundry/gateway/LlmUrlUtils.java)使用非 `/v1` 版本前缀时应填写完整接口路径。地址会在管理端显示，凭据填入 API Key 或额外请求头。
- SSE 流关闭时若既无结束标记（OpenAI `[DONE]` / Anthropic `message_stop`）也无 `finish_reason`/`stop_reason`，判定为流式提前中断：首字节前按可重试异常处理，已流式输出后以 `LLM_ERROR` 结束。模型因 `length`/`max_tokens` 截断时，最终正文附带截断提示，工具调用参数截断则直接失败而不执行。
- 网关支持显式 `tool_choice` 约束（OpenAI `"none"` / Anthropic `{"type":"none"}`）与 Prompt Cache 遥测：OpenAI/DashScope 兼容响应解析 `cached_tokens` / `prompt_cache_hit_tokens`，Anthropic 请求自动在系统提示、工具列表与末尾消息注入 `ephemeral` 缓存断点并解析 `cache_read_input_tokens`。

## 重试与取消

- 仅当模型错误可重试、尚未发出思考或正文增量且未取消时，执行器才可重试。已展示的输出无法撤回。
- 取消尚未运行的任务时，队列移除成功即可写入取消终态并释放队位。已出队的任务由执行线程处理取消。
- Playground 停止生成时断开 SSE，已有 Run ID 时通过 [PlaygroundRunCanceller](../../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java) 另发取消请求。断开输出无法证明后端已经停止。取消生效时 Run 为 `FAILED`，事件错误码为 [RunFailureCode.CANCELLED](../../src/main/java/com/agentfoundry/runtime/RunFailureCode.java)。查运行记录确认终态，远端工具或计费仍可能继续。
- 管理端的在途模型连通性测试与 MCP 同步同样复用 [CancellationToken](../../src/main/java/com/agentfoundry/common/concurrent/CancellationToken.java)，经 [OperationRegistry](../../src/main/java/com/agentfoundry/operation/OperationRegistry.java) 按操作键取消。
- 调度异常时即使落库失败也要发出 `run_failed`。会话活跃时间更新失败不能改写已完成的 Run。

## 扩展执行器

`runtime` 保持纯执行内核定位，不访问数据库、不接触加解密。新增 [AgentExecutor](../../src/main/java/com/agentfoundry/runtime/AgentExecutor.java) 时复用 [AgentRunSpec](../../src/main/java/com/agentfoundry/runtime/AgentRunSpec.java)、[ModelEndpoint](../../src/main/java/com/agentfoundry/runtime/ModelEndpoint.java)、[RunRecorder](../../src/main/java/com/agentfoundry/runtime/RunRecorder.java)、[AgentEvent](../../src/main/java/com/agentfoundry/runtime/AgentEvent.java) 和 [CancellationToken](../../src/main/java/com/agentfoundry/common/concurrent/CancellationToken.java)。外部执行器须隔离工作目录、限制工具与参数，不得继承数据库凭据和主密钥。
