# Agent Runtime 与单机会话调度设计

本文档定义 `session` 与 `runtime` 两层的核心执行模型，确保 Agent Loop 独立于具体 IM 渠道，并在单机环境下安全、有序、高并发地执行。

---

## 1. 单机按 Session 串行调度（SessionDispatcher）

### 设计目标
- 同一 `session_key`（同一私聊用户或同一群聊）内的请求 **FIFO 严格串行**，防止并发读写同一上下文造成消息乱序或重复工具调用。
- 不同 `session_key` 之间 **完全并发**，充分利用 Java 25 虚拟线程。
- 不依赖 Redis / MQ，单机内零外部状态依赖。

### 核心结构
```java
// 概念结构示意
class SessionDispatcher {
    // key = sessionKey, value = 该会话专属的串行执行单元
    private final ConcurrentHashMap<String, SessionActor> actors = new ConcurrentHashMap<>();
    private final ExecutorService virtualExecutor = Executors.newVirtualThreadPerTaskExecutor();
}
```

- 每个 `SessionActor` 内部维护一个有界队列 `ArrayBlockingQueue<Runnable>(maxQueueSize)`（默认 `maxQueueSize = 10`）以及一个原子运行标记 `AtomicBoolean running`。
- **入队流程**：
  1. 收到已落入 `channel_inbound_message`（状态为 `QUEUED`）或来自 Web Playground 的 `InboundMessage`，尝试 `offer` 到对应 `SessionActor` 队列。
  2. 若队列已满，立即通过对应渠道回复“当前排队请求过多，请稍后再试”（收件箱状态同步更新为 `FAILED` 并记录原因），不阻塞调用线程。
  3. 若入队成功且 `running.compareAndSet(false, true)` 成功，则在 `virtualExecutor` 中拉起消费循环，依次处理完队列中所有待执行任务；开始执行时将收件箱状态置为 `PROCESSING`，结束后置为 `COMPLETED` / `FAILED`。
- **内存回收**：定时扫描长时间空闲（如超过 30 分钟且队列为空、`running == false`）的 `SessionActor` 并从 `ConcurrentHashMap` 移除，防止内存泄漏。

---

## 2. 统一流式事件模型（`AgentEvent`）

Agent Runtime 不关心上游是飞书还是 Web Playground，执行期间只通过回调接口 `AgentEventListener` 发出强类型 `sealed interface AgentEvent`：

```java
public sealed interface AgentEvent {
    record RunStarted(long runId, long sessionId) implements AgentEvent {}
    record StepStarted(int step) implements AgentEvent {}
    record ReasoningDelta(String delta) implements AgentEvent {}       // 推理模型思考增量 (DeepSeek-R1 / Claude thinking)
    record TextDelta(String delta) implements AgentEvent {}            // 正文增量
    record ToolCallStarted(String toolCallId, String displayName, String argumentsJson) implements AgentEvent {}
    record ToolCallFinished(String toolCallId, String displayName, boolean isError, long durationMs, String preview) implements AgentEvent {}
    record RunCompleted(long runId, String finalText, int steps, int promptTokens, int completionTokens) implements AgentEvent {}
    record RunFailed(long runId, String errorCode, String userMessage) implements AgentEvent {}
}
```

- **Web Playground**：通过 `SseEmitter` 将每个 `AgentEvent` 序列化为标准 SSE（`event: text_delta`, `event: tool_call_started` 等）推送给 React 前端。
- **飞书渠道**：通过 `FeishuStreamingCardSink` 消费同一套事件，将进度与正文节流刷新到 CardKit 2.0 卡片。

---

## 3. 可插拔执行引擎 SPI（`AgentExecutor`）

为同时兼顾“通用多模型 + MCP 强可控运行”与未来“接入宿主机外部 Coding CLI（如 Claude Code CLI / Codex CLI）”的扩展需求，Runtime 层抽象出统一的 `AgentExecutor` SPI，由 `AgentExecutorRegistry` 按 `agent.runtime_type` 路由分发：

```java
public enum AgentRuntimeType {
    NATIVE,           // 一期默认实现：基于 OkHttp ModelGateway + 官方 MCP SDK Client 的自研 Agent Loop
    CLAUDE_CODE_CLI,  // 二期预留：宿主机 Claude Code CLI headless(stream-json) 包装
    CODEX_CLI         // 二期预留：宿主机 Codex CLI (exec --json) 包装
}

public interface AgentExecutor {
    AgentRuntimeType runtimeType();

    /**
     * 执行单次 AgentRun，过程中通过 listener 持续发射统一 AgentEvent，
     * 响应 cancellationToken 取消信号（切断 HTTP 流或终止子进程）。
     */
    AgentRunResult execute(
        AgentExecutionContext context,
        AgentEventListener listener,
        CancellationToken cancellationToken
    );
}
```

### 扩展契约约束
1. **接入层零感知**：无论底层是 `NativeAgentExecutor` 还是未来的 `CliAgentExecutor`，对外都只输出同一套 `AgentEvent` 与 `AgentRunResult`，飞书卡片、Web Playground、幂等与排队逻辑完全复用。
2. **外部会话映射预留**：`chat_session.external_runtime_session_id` 预留给未来 CLI `--resume` 场景，使外部引擎的会话恢复与平台 `session_key` 保持一一对应。
3. **未来 CLI 引擎安全前置要求**：若后续启用 CLI 类型 Executor，必须强制隔离工作目录、通过白名单参数显式限制内置危险工具，且绝不向子进程透传平台数据库密码或加解密主密钥等敏感环境变量。

---

## 4. `NativeAgentExecutor` 核心执行流程（一期实现）

```text
1. 创建 agent_run (status = RUNNING)，加载 Agent、Model、Provider、绑定的 MCP 工具定义
2. 加载最近 history_window_size 条历史消息，并执行【上下文合法性修复】：
   - 若起点落在 TOOL 消息或残缺的 tool_calls 中间，向后跳过至第一条合法 USER 消息
   - 群聊的 USER 消息按 "[{senderName}]: {content}" 格式化（不污染原始 DB 存储，仅在构造 Prompt 时拼装）
3. 追加当前触发的 USER 消息
4. 启动总超时控制（run_timeout_seconds，默认 180s），绑定本次 Run 的 CancellationToken（可取消底层在途 LLM OkHttp Call 与 MCP 工具调用）
5. 循环 step = 1 .. agent.maxSteps:
   a. 发射 StepStarted(step)
   b. 调用 ModelGateway.streamChat(...)：
      - 收到 ReasoningDelta / TextDelta 实时转发给 AgentEventListener
      - 收集本轮完整的文本、思考内容、toolCalls 列表与 token usage
   c. 累加 promptTokens / completionTokens
   d. 若 toolCalls 为空：
      - 落盘最终 ASSISTANT 消息
      - 更新 agent_run(COMPLETED)
      - 发射 RunCompleted 并退出循环
   e. 若 toolCalls 非空：
      - 落盘本轮 ASSISTANT(tool_calls) 消息
      - 遍历（或并发）执行每个 toolCall：
        * 发射 ToolCallStarted
        * 调用 McpToolRouter.execute(toolCall, timeout)
        * 对结果执行截断（agent.toolResultMaxChars）
        * 若异常或超时，封装为 isError=true 的可读错误文本
        * 落盘 TOOL 消息
        * 发射 ToolCallFinished
      - 继续进入 step + 1
6. 若循环耗尽仍未产出最终回答：
   - 更新 agent_run(MAX_STEPS_EXCEEDED)
   - 生成兜底说明并落盘，发射 RunCompleted/RunFailed 通知用户
```

---

## 5. 取消、超时与异常处理策略

| 异常场景 | 处理方式 | 对用户表现 |
| :--- | :--- | :--- |
| 单次 MCP 工具超时 / 报错 | 捕获并转化为 `ToolResult(isError=true)` 回填给模型，不中断整个 Run | 模型自行决定重试或解释“某工具暂时不可用” |
| 模型 HTTP 429 / 5xx | 仅在**尚未输出任何字节前**执行有限次指数退避重试（最多 2 次）；已开始流式输出则不静默重试 | 重试仍失败时终止本轮并提示“模型服务暂时繁忙” |
| 达到 `max_steps` | 强制跳出循环，状态记为 `MAX_STEPS_EXCEEDED` | 告知用户“执行步数已达上限，请拆解问题或稍后重试” |
| 达到 `run_timeout_seconds` | 触发 `CancellationToken` 取消正在进行的 LLM 请求或 MCP 工具调用，状态记为 `TIMEOUT` | 告知用户“任务执行超时，请缩小查询范围重试” |
| Web Playground 用户主动点击停止 | 前端断开 SSE 或调取消接口，触发同一 `CancellationToken` 停止后端在途请求 | 立即停止扣费与工具调用 |
