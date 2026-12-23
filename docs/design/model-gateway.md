# Model Gateway 设计（基于 OkHttp 自研 LLM 客户端）

本模块负责与外部大模型厂商 API 通信，一期基于 **OkHttp + `okhttp-sse`** 自研轻量级客户端，优先支持最通用的两套协议：**OpenAI Compatible** 与 **Anthropic Messages**。

---

## 1. 统一接口抽象

上层 `AgentRuntime` 只依赖 `LlmClient` 统一接口，不感知底层是 OpenAI、DeepSeek 还是 Anthropic：

```java
public interface LlmClient {
    LlmProtocol protocol();

    /**
     * 发起流式对话请求，实时回调增量事件，并在流结束后返回汇总结果。
     */
    LlmResponse streamChat(
        LlmRequest request,
        LlmStreamHandler handler,
        CancellationToken cancellationToken
    );
}
```

### 统一数据模型
- **`LlmRequest`**：包含 `baseUrl`、`apiKey`、`extraHeaders`、`modelCode`、`systemPrompt`、`List<LlmMessage> messages`、`List<ToolDefinition> tools`、`temperature`、`maxTokens`、`timeoutSeconds`。
- **`LlmStreamHandler`**：
  - `onReasoningDelta(String delta)`
  - `onTextDelta(String delta)`
- **`LlmResponse`**：聚合后的完整响应，包含 `text`、`reasoningContent`、`List<ToolCall> toolCalls`、`finishReason`、`TokenUsage(promptTokens, completionTokens)`。

---

## 2. 两套协议的适配细节

### 2.1 `OPENAI` 协议适配器（兼容 OpenAI / DeepSeek / 通义 / Gemini 兼容端点）
- **端点**：`POST {baseUrl}/v1/chat/completions`（若用户配置的 `baseUrl` 已以 `/v1` 结尾则自动归一化，避免拼出 `/v1/v1/...`）。
- **鉴权**：`Authorization: Bearer {apiKey}`。
- **请求体要点**：
  - `stream: true`
  - `stream_options: {"include_usage": true}`（用于在最后一个 chunk 获取 Token 用量；部分兼容厂商若不支持，可容错忽略空 usage）。
  - `messages`：`system` 放首位；`assistant` 带 `tool_calls`；`tool` 带 `tool_call_id`。
  - `tools`：转为标准 `{"type": "function", "function": {"name", "description", "parameters"}}`。
- **SSE 流式解析要点**：
  - 忽略 `data: [DONE]` 与空心跳行。
  - **正文**：读取 `choices[0].delta.content`。
  - **思考内容**：读取 `choices[0].delta.reasoning_content`（覆盖 DeepSeek-R1 等主流兼容实现）。
  - **流式 ToolCall 增量聚合（关键）**：OpenAI 流式模式下 `delta.tool_calls` 按 `index` 分片推送（首个分片给 `id` 和 `function.name`，后续分片逐段拼接 `function.arguments`）。适配器内部必须维护 `Map<Integer, ToolCallAccumulator>` 按 `index` 正确拼接完整参数 JSON。

### 2.2 `ANTHROPIC` 协议适配器（Anthropic Messages API 及兼容厂商）
- **端点**：`POST {baseUrl}/v1/messages`（同样做 `/v1` 路径归一化）。
- **鉴权与版本头**：
  - `x-api-key: {apiKey}`
  - `anthropic-version: 2023-06-01`
- **请求体要点**：
  - `system` 为顶层字段，不放在 `messages` 数组中。
  - `max_tokens` 在 Anthropic API 中为**必填项**（若 Agent 和 Model 均未配置，默认兜底 `4096`）。
  - `messages` 转换规则：
    - 统一 `ASSISTANT(tool_calls)` 转换为 `role: "assistant"` 下的 `content` block 数组（含 `text` 与 `tool_use` 块）。
    - 连续多个 `TOOL` 结果消息必须合并为**单条 `role: "user"` 消息**，内部包含多个 `{"type": "tool_result", "tool_use_id": "...", "content": "...", "is_error": ...}` 块（Anthropic 严格要求 `user`/`assistant` 交替）。
  - `tools`：转为 `{"name", "description", "input_schema": ...}`。
- **SSE 流式解析要点**：
  - `message_start`：提取初始 `usage.input_tokens`。
  - `content_block_start`：根据 `content_block.type` 识别 `text` / `thinking` / `tool_use`（记录 `index → id, name`）。
  - `content_block_delta`：
    - `text_delta` → 回调 `onTextDelta`
    - `thinking_delta` → 回调 `onReasoningDelta`
    - `input_json_delta` → 拼接到对应 `index` 的 `tool_use` 参数缓冲中
  - `message_delta`：提取 `stop_reason` 与最终 `usage.output_tokens`。

---

## 3. OkHttp 连接池、超时与取消机制

- **全局单例复用**：Spring 容器初始化一个全局 `OkHttpClient`（配置合理连接池如 `maxIdleConnections=32, keepAliveDuration=5min`、`connectTimeout=15s`）。
- **按请求定制超时**：通过 `baseClient.newBuilder().readTimeout(timeoutSeconds, SECONDS).build()` 复用底层连接池与 Dispatcher，不重复创建线程池。
- **流式取消**：SSE 连接通过 `EventSources.createFactory(client).newEventSource(request, listener)` 创建，将 `EventSource` 注册到 `CancellationToken`；超时或用户停止时调用 `eventSource.cancel()` 立即切断 TCP 流。
- **错误响应解析**：非 2xx 响应时读取错误体提取厂商 `error.message` 包装为 `LlmApiException(statusCode, retryable, safeMessage)`，且**绝不把请求头中的 `apiKey` 打进异常日志**。

---

## 4. 连通性测试与单元测试策略

- **后台连通性测试**：提供 `POST /api/admin/providers/{id}/test` 接口，使用所选测试模型发一次极简短请求（`max_tokens=16`），返回连通状态与首字延迟。
- **离线单测覆盖**：使用 `okhttp3:mockwebserver` 构造真实 OpenAI / Anthropic 多分片 SSE 响应（包含多工具并发调用分片、reasoning 思考分片、429 错误、断流异常），确保协议解析零依赖外部真 Key 即可稳定回归。
