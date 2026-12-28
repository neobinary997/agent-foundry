# 会话调度与 Agent 执行

## 会话与上下文

[同一会话](../business-rules.md#消息触发与会话隔离)通过 [MessageDispatcher](../../src/main/java/com/agentfoundry/session/MessageDispatcher.java) 入队并由 `session` 内部生成与校验会话键，按入队顺序串行执行，不同会话可以并发。[执行队列](../../src/main/java/com/agentfoundry/common/concurrent/InMemoryKeyedSerialExecutor.java)（由 [SessionConfiguration](../../src/main/java/com/agentfoundry/session/SessionConfiguration.java) 独立装配）满时直接失败。上轮结束后、本轮用户消息写入前加载历史，避免遗漏上轮回答或重复本轮输入。

[历史窗口](../../src/main/java/com/agentfoundry/session/SessionContextLoader.java)按最近 `N` 轮用户消息加载历史（附安全行数上限），避免多步工具调用后按原始行数截断导致下一轮丢失整段上下文；从首条用户消息开始回放，排除[内置检索调用及其结果](knowledge-base.md#历史与运行记录)。同一步的 MCP 结果齐全时保留整组，缺失时只保留非空的助手正文。跳过孤立的工具结果。

单次 Run 内通过[上下文预算管理](../../src/main/java/com/agentfoundry/runtime/ContextBudgetManager.java)按模型 `contextWindow`（未配置时默认 `65536`）控制发往模型的请求视图（不改写落库历史）：在预算软阈值内保持前缀不变以利于缓存命中；超阈值后依次折叠较早步骤的工具输出、按完整轮次淘汰最早历史、必要时对超长当步输出做紧急收缩，并结合上一步真实 `promptTokens` 校准估算。每步完成发出 `StepFinished` 事件记录耗时、Token、Prompt Cache 命中数与压缩状态。

## 步数与超时

每轮推理计一步，包括最终回答。模型重试和同轮工具调用不额外计步；同一步内连续的只读 MCP 工具（声明 `readOnlyHint = true`）由[工具执行协调器](../../src/main/java/com/agentfoundry/runtime/ToolExecutionCoordinator.java)在虚拟线程上并行执行并按原调用顺序回填，写操作、未声明只读的工具及内置 `knowledge_search` 保持串行。到达最后一步时默认保留系统提示词与工具列表前缀以延续 Prompt Cache，同时显式下发 `tool_choice = none` 并在请求视图末尾追加不落库的收尾提醒（厂商拒收 `tool_choice = none` 时自动降级为省略工具列表）；若模型仍返回工具调用，不再执行工具，直接以 `MAX_STEPS_EXCEEDED` 结束。单次 Run 内对同参数重复调用和单工具连续失败启用[循环护栏](../../src/main/java/com/agentfoundry/runtime/ToolLoopGuard.java)，跳过无效重调并回填纠偏提示；若同参非报错调用的输出持续有实质推进（如异步状态轮询），放宽至进展上限，避免误杀合法轮询。

总超时从进入[执行器](../../src/main/java/com/agentfoundry/runtime/NativeAgentExecutor.java)起算，包含[知识库检索](knowledge-base.md#agent-检索模式)，排队和准备上下文不计入；每步模型请求按剩余截止时间收紧超时预算。单次工具超时按[工具失败](mcp-integration.md#失败与截断)处理，总超时或用户取消立即终止 Run，不落库已取消的工具结果。

## 模型网关

[网关](../../src/main/java/com/agentfoundry/gateway/)负责协议转换、错误脱敏和取消，不自行重放请求。模型配置、凭据与维度由调用方校验。SSE 分片、工具参数拼接和批量向量顺序见[协议测试](../../src/test/java/com/agentfoundry/gateway/)。

- [厂商地址](../../src/main/java/com/agentfoundry/gateway/LlmUrlUtils.java)使用非 `/v1` 版本前缀时应填写完整接口路径。地址会在管理端显示，凭据填入 API Key 或额外请求头。
- SSE 流关闭时若既无结束标记（OpenAI `[DONE]` / Anthropic `message_stop`）也无 `finish_reason`/`stop_reason`，判定为流式提前中断：首字节前按可重试异常处理，已流式输出后以 `LLM_ERROR` 结束。模型因 `length`/`max_tokens` 截断时，最终正文附带截断提示，工具调用参数截断则直接失败而不执行。
- 网关支持显式 `tool_choice` 约束（OpenAI `"none"` / Anthropic `{"type":"none"}`）与 Prompt Cache 遥测：OpenAI/DashScope 兼容响应解析 `cached_tokens` / `prompt_cache_hit_tokens`，Anthropic 请求自动在系统提示、工具列表与末尾消息注入 `ephemeral` 缓存断点并解析 `cache_read_input_tokens`。

## 重试与取消

- 仅当模型错误可重试、尚未发出思考或正文增量且未取消时，执行器才可重试。已展示的输出无法撤回。
- Playground 停止生成时断开 SSE，已有 Run ID 时通过 [PlaygroundRunCanceller](../../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java) 另发取消请求。断开输出无法证明后端已经停止。取消生效时 Run 为 `FAILED`，事件错误码为 [RunFailureCode.CANCELLED](../../src/main/java/com/agentfoundry/runtime/RunFailureCode.java)。查运行记录确认终态，远端工具或计费仍可能继续。
- 管理端的在途模型连通性测试与 MCP 同步同样复用 [CancellationToken](../../src/main/java/com/agentfoundry/common/concurrent/CancellationToken.java)，经 [OperationRegistry](../../src/main/java/com/agentfoundry/operation/OperationRegistry.java) 按操作键取消。
- 调度异常时即使落库失败也要发出 `run_failed`。会话活跃时间更新失败不能改写已完成的 Run。

## 扩展执行器

`runtime` 保持纯执行内核定位，不访问数据库、不接触加解密。新增 [AgentExecutor](../../src/main/java/com/agentfoundry/runtime/AgentExecutor.java) 时复用 [AgentRunSpec](../../src/main/java/com/agentfoundry/runtime/AgentRunSpec.java)、[ModelEndpoint](../../src/main/java/com/agentfoundry/runtime/ModelEndpoint.java)、[RunRecorder](../../src/main/java/com/agentfoundry/runtime/RunRecorder.java)、[AgentEvent](../../src/main/java/com/agentfoundry/runtime/AgentEvent.java) 和 [CancellationToken](../../src/main/java/com/agentfoundry/common/concurrent/CancellationToken.java)。外部执行器须隔离工作目录、限制工具与参数，不得继承数据库凭据和主密钥。
