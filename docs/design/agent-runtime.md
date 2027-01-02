# 会话调度与 Agent 执行

## 会话与上下文

[同一会话](../business-rules.md#消息触发与会话隔离)通过 [MessageDispatcher](../../src/main/java/com/agentfoundry/session/MessageDispatcher.java) 入队并由 `session` 内部生成与校验会话键，按入队顺序串行执行，不同会话可以并发。[执行队列](../../src/main/java/com/agentfoundry/common/concurrent/InMemoryKeyedSerialExecutor.java)（由 [SessionConfiguration](../../src/main/java/com/agentfoundry/session/SessionConfiguration.java) 独立装配）满时直接失败。上轮结束后、本轮用户消息写入前加载历史，避免遗漏上轮回答或重复本轮输入。

[历史窗口](../../src/main/java/com/agentfoundry/session/SessionContextLoader.java)按最近 `N` 条用户提问选择轮次，依次回放提问、已配对的 MCP 调用参数与结果，以及成功完成时的最终回复正文。群聊保留发言人前缀。失败、取消、超时或超限的轮次也保留已完成的 MCP 步骤，不把失败提示当成最终回复。

[跨轮查询](../../src/main/resources/mapper/ChatMessageMapper.xml)沿用会话和用户隔离。调用与结果在同一 Run 的同一步内按调用 ID 和工具名匹配，并行结果按调用顺序回放。跳过缺失、歧义或损坏的配对，不回放中间正文、推理和[内置知识检索](knowledge-base.md#历史与运行记录)。运行详情和 Playground 仍展示原有记录。历史工具是否可继续使用见[MCP 工具权限](mcp-integration.md#工具权限)。

单次 Run 内通过[上下文预算管理](../../src/main/java/com/agentfoundry/runtime/internal/ContextBudgetManager.java)按模型 `contextWindow`（未配置时默认 `65536`）控制发往模型的请求视图（不改写落库历史）：在预算软阈值内保持前缀不变以利于缓存命中；超阈值后依次折叠较早步骤的工具输出、按完整轮次淘汰最早历史、必要时对超长当步输出做紧急收缩，并结合上一步真实 `promptTokens` 校准估算。每步完成发出 `StepFinished` 事件记录耗时、Token、Prompt Cache 命中数与压缩状态。

预算计算保留初次估算值。历史超出阈值后按消息更新折叠前后的原始成本差额，整轮移除后再按原规则校准。工具组、末步提醒和最终紧急收缩沿用同一预算与保护规则。

## 装配与执行

1. [会话调度器](../../src/main/java/com/agentfoundry/session/DefaultSessionDispatcher.java)先通过 [AgentRunner](../../src/main/java/com/agentfoundry/assembly/AgentRunner.java) 校验准入，排队期间不持有模型凭据。出队后重新校验 Agent 和模型，按本轮历史窗口回放，再写入用户消息。
2. [ChatModelFactory](../../src/main/java/com/agentfoundry/llm/ChatModelFactory.java) 将协议客户端、凭据、模型参数和并发准入绑定到本轮 [ChatModel](../../src/main/java/com/agentfoundry/runtime/api/ChatModel.java)。厂商拒绝低推理强度时，回退状态仅在本轮有效。
3. [RunContextBuilder](../../src/main/java/com/agentfoundry/assembly/RunContextBuilder.java) 组装系统提示词、历史、当轮输入和执行限制。自动检索使用无渠道前缀的原始问题。按需检索和获准的远程工具由 [ToolAssembler](../../src/main/java/com/agentfoundry/assembly/ToolAssembler.java) 转成可调用的 Tool。检索正文和调用参数的保存限制见[历史与运行记录](knowledge-base.md#历史与运行记录)。
4. [AgentRuntime](../../src/main/java/com/agentfoundry/runtime/AgentRuntime.java) 用构造器接收模型，每次执行创建独立的 [AgentLoop](../../src/main/java/com/agentfoundry/runtime/internal/AgentLoop.java)。内核通过 [RunRecorder](../../src/main/java/com/agentfoundry/runtime/api/RunRecorder.java) 回传消息和终态。[SessionRunRecorder](../../src/main/java/com/agentfoundry/session/SessionRunRecorder.java) 绑定可信的会话与 Run，另行保存检索摘要。终态先记录再通知。会话开始和检索开始由平台扩展事件表达。

绑定技能的 Agent 还会装配[技能目录与内置工具](skills.md#运行流程)。显式加载在首步模型请求前执行，共用工具的超时、取消、记录与事件处理。推理步数只统计模型步骤。

## Playground 历史与运行记录

- [会话存储](../../src/main/java/com/agentfoundry/session/DefaultPlaygroundSessionStore.java)在同一快照中先找用户消息边界，再取完整窗口。`beforeId` 必须是本人可见的用户消息，`afterId` 可指向尚未结束的轮次。游标失效时返回最新窗口并标记 `reset`。写入与清理按[会话归属](../business-rules.md#playground-归属)处理。
- 首次发送由服务端创建会话，`session_info` 先于执行事件。`run_started` 携带同会话排队时间，自动检索开始时发出 `retrieval_started`。收到成功终态后即可追问，前端按 Run 和消息 ID 合并[增量历史](../../frontend/src/hooks/use-playground-history.ts)，保留步骤遥测。停止和断流时通过已知 Run 查询结果，未确认时可重试。
- [运行列表](../../src/main/java/com/agentfoundry/session/AgentRunAdminService.java)连续翻页使用上一页末条 ID，原页码链接仍可打开。筛选变化会重置游标。独立计数与取页复用相同可见性规则，数据变化时两次请求可能观察到不同快照。
- 单实例启动时，[运行登记](../../src/main/java/com/agentfoundry/session/RunRegistration.java)将上次中断的排队或执行任务标记为失败。不会自动重放外部工具或卡片。切换版本时先停止旧实例。

## 步数与超时

每轮推理计一步，包括最终回答。模型重试和同轮工具调用不额外计步；同一步内连续的只读 MCP 工具（声明 `readOnlyHint = true`）由[工具执行协调器](../../src/main/java/com/agentfoundry/runtime/internal/ToolExecutionCoordinator.java)限量并发执行，完成事件按实际完成顺序发送，消息按原调用顺序回填，写操作、未声明只读的工具及内置 `knowledge_search` 保持串行。到达最后一步时默认保留系统提示词与工具列表前缀以延续 Prompt Cache，同时显式下发 `tool_choice = none` 并在请求视图末尾追加不落库的收尾提醒（厂商拒收 `tool_choice = none` 时自动降级为省略工具列表）；若模型仍返回工具调用，不再执行工具，直接以 `MAX_STEPS_EXCEEDED` 结束。单次 Run 内对同参数重复调用和单工具连续失败启用[循环护栏](../../src/main/java/com/agentfoundry/runtime/internal/ToolLoopGuard.java)，跳过无效重调并回填纠偏提示；若同参非报错调用的输出持续有实质推进（如异步状态轮询），放宽至进展上限，避免误杀合法轮询。

[总时限](../../src/main/java/com/agentfoundry/runtime/api/RunDeadline.java)从开始构建本轮上下文起算，覆盖工具装配、[知识库检索](knowledge-base.md#agent-检索模式)、模型调用和工具执行。此前的会话排队和历史加载单独统计。[模型准入](../../src/main/java/com/agentfoundry/llm/ModelAdmission.java)按端点限制并发和等待数量，等待算入 Run 时限。排队已满会立即提示，获取名额后按剩余时间设置请求超时。单次工具超时按[工具失败](mcp-integration.md#失败与截断)处理，总超时或用户取消立即终止 Run，不落库已取消的工具结果。

## 模型协议适配

[协议客户端](../../src/main/java/com/agentfoundry/model/)负责协议转换、错误脱敏和取消，不自行重放请求。模型配置、凭据与维度由调用方校验。SSE 分片、工具参数拼接和批量向量顺序见[协议测试](../../src/test/java/com/agentfoundry/model/)。

- 在 [Agent 编辑页](../../frontend/src/pages/AgentsPage.tsx)按 Agent 选择「低推理强度」。默认沿用供应商策略，只有标记支持推理的 OpenAI 兼容模型可选。切换模型后需重新选择。保存沿用 [运行时配置](../../src/main/java/com/agentfoundry/agent/NativeRuntimeConfig.java)，Playground 和渠道共用，作用于该 Agent 的所有推理步骤。低强度可能损失复杂任务质量，启用前应验证模型和工作负载。百炼 GLM-5.4 支持 [`reasoning_effort=low`](https://help.aliyun.com/zh/model-studio/glm)，仍可产生思考片段。
- 仅在无流式输出、未取消且服务端以 400 或 422 明确拒绝 `reasoning_effort` 时，执行器可在剩余重试和时间预算内移除参数，同一 Run 后续步骤沿用供应商默认值。思考与正文首个非空白片段分别记 DEBUG 耗时，从本步骤请求准入前起算，包含等待与重试。用户侧测量另见[实测报告](../iterations/latency-results.md)。
- [厂商地址](../../src/main/java/com/agentfoundry/model/LlmUrlUtils.java)使用非 `/v1` 版本前缀时应填写完整接口路径。地址会在管理端显示，凭据填入 API Key 或额外请求头。
- SSE 流关闭时若既无结束标记（OpenAI `[DONE]` / Anthropic `message_stop`）也无 `finish_reason`/`stop_reason`，判定为流式提前中断：首字节前按可重试异常处理，已流式输出后以 `LLM_ERROR` 结束。模型因 `length`/`max_tokens` 截断时，最终正文附带截断提示，工具调用参数截断则直接失败而不执行。
- 协议客户端支持显式 `tool_choice` 约束（OpenAI `"none"` / Anthropic `{"type":"none"}`）与 Prompt Cache 遥测：OpenAI/DashScope 兼容响应解析 `cached_tokens` / `prompt_cache_hit_tokens`，Anthropic 请求自动在系统提示、工具列表与末尾消息注入 `ephemeral` 缓存断点并解析 `cache_read_input_tokens`。

## 重试与取消

- 仅当模型错误可重试、尚未发出思考或正文增量且未取消时，执行器才可重试。已展示的输出无法撤回。
- 取消尚未运行的任务时，队列移除成功即可写入取消终态并释放队位。已出队的任务由执行线程处理取消。
- Playground 停止生成时断开 SSE，已有 Run ID 时通过 [PlaygroundRunCanceller](../../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java) 另发取消请求。断开输出无法证明后端已经停止。取消生效时 Run 为 `FAILED`，事件错误码为 [RunFailureCode.CANCELLED](../../src/main/java/com/agentfoundry/runtime/api/RunFailureCode.java)。查运行记录确认终态，远端工具或计费仍可能继续。
- 管理端的在途模型连通性测试与 MCP 同步同样复用 [CancellationToken](../../src/main/java/com/agentfoundry/runtime/api/CancellationToken.java)，经 [OperationRegistry](../../src/main/java/com/agentfoundry/operation/OperationRegistry.java) 按操作键取消。
- 调度异常时即使落库失败也要发出 `run_failed`。会话活跃时间更新失败不能改写已完成的 Run。

## 脱敏运行测量

仅在隔离实验进程将 `logging.level.run.metrics=DEBUG`，保持其他日志级别不变。按专用 logger 隔离输出，取 `RUN_METRIC ` 后的 JSON，每个 Run 一份 JSONL。不要采集通用 DEBUG、原始 SSE 或 HTTP 负载。[采集器](../../src/main/java/com/agentfoundry/runtime/internal/RunMetrics.java)只输出统计、受控状态和有序槽位，不输出提示、参数、正文、推理、凭据、厂商调用 ID 或工具名。诊断不写库，不改变公共事件。日志与估算也有开销，对照双方使用相同设置。复现见[物流基线](../iterations/logistics-baseline.md)。

- **时钟**。同一进程单调时钟，`us` 微秒，`Ms` 毫秒。dispatch 从服务端调度提交到终态通知前，不含浏览器和网络。queue 分开记录入队前与等待。pre 从 RunDeadline 起算，包含装配与第 0 步。模型尝试包含端点准入，获得名额后才有 admissionUs。退避另计。batch 是连续工具组的协调墙钟，含事件与回填。并行调用各自耗时不可相加。step 覆盖该步尝试、退避、工具与记录，不能重复累加。未发完成步骤的内核失败另记 unfinished，准备或排队失败可能只有调度记录。缺失阶段均为 unknown。
- **关联**。按 Run、步、尝试序号识别每次 ChatModel 调用，包括失败、回退和中断。尝试数无法证明上游实际收到的 HTTP 次数。slots 为模型返回顺序，按本轮装配顺序从 0 编号，未注册为 -1。显式加载单列 initial。已接受调用的脱敏 ID 由步号和组内序号构成。tool 行按协调器收到结果的顺序排列，区分护栏拦截和实际调用。MCP 的 invoked 表示本地进入客户端，远端结果仍可能未知。错误与未执行须另查。长度按 Java UTF-16 单元，截断表示工具侧已知裁剪或资源分页，后续上下文折叠另记。
- **用量**。[协议计数](../../src/main/java/com/agentfoundry/model/StreamUsage.java)保留最新累计值，null 表示 unknown。OpenAI 命中已含在输入中，Anthropic 普通输入、读和写相加才是平台输入。归一化缺项按零，命中限于总输入。只有完整返回且被内核接受的用量进入 Run。失败、中断或缺报仍可能计费。费用估算和账单独立，缺价格时不估价。
- **估算**。在预算处理后对每次 ChatRequest 使用[原有启发式](../../src/main/java/com/agentfoundry/runtime/internal/ContextBudgetManager.java)，按 ASCII 与非 ASCII 长度、消息和调用开销、定义 JSON 分项估算 Token。目录从系统后缀、自动知识从当前提问前缀分离，历史按裁剪后的边界，当前工具结果按装配槽区分 MCP、按需知识、技能指令和资源。其余本轮消息包括请求参数与收尾提醒。残差为有输入报告时的归一化输入减未校准分项之和，受分词、协议包装和舍入影响。calibrated 是预算校准值。所有尝试累计只描述构造的请求视图，含未必送达的重试。

## 扩展模型与工具

[独立调用示例](../../src/test/java/com/agentfoundry/runtime/AgentRuntimeTest.java)只需提供 ChatModel 和 [RunContext](../../src/main/java/com/agentfoundry/runtime/api/RunContext.java)。模型实现应传递取消信号，单次调用仅尝试一次，并将可展示的错误映射为 [ModelException](../../src/main/java/com/agentfoundry/runtime/api/ModelException.java)。[ModelStep](../../src/main/java/com/agentfoundry/runtime/internal/ModelStep.java) 统一决定重试或收尾降级。

新增能力在装配层处理授权和运行范围。可调用操作适配为 [Tool](../../src/main/java/com/agentfoundry/runtime/api/Tool.java)，指令和参考资料直接构造消息。敏感工具应提供安全的[历史文本与事件预览](../../src/main/java/com/agentfoundry/runtime/api/ToolResult.java)。有状态工具每轮重新创建。工具返回后，`Tool.onResult` 同步提交本次调用的元数据。提交失败会终止本轮，普通工具错误仍通过 `ToolResult` 回填。工具与模型实现都要响应取消，内核结束等待后，远端操作仍可能继续。
