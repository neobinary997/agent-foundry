# 远程 MCP 接入与工具管理设计

本模块基于 **MCP 官方纯协议库 `io.modelcontextprotocol.sdk:mcp`（`2.2.x`）** 封装轻量级远程 MCP（Model Context Protocol）客户端（仅引入纯协议 SDK，不引入 `spring-ai` starter 等重型框架；原生对齐 Spring Boot 4 的 **Jackson 3** 与 JDK 标准库 **`java.net.http.HttpClient`**），一期专注支持 **Streamable HTTP** 与 **SSE** 两种远程传输方式，面向查询与安全操作工具。

---

## 1. 支持的传输模式（一期）

| 传输模式 | `transport_type` | SDK 传输实现与通信方式 |
| :--- | :--- | :--- |
| **Streamable HTTP**（推荐、MCP 新标准） | `STREAMABLE_HTTP` | 对应官方 `HttpClientStreamableHttpTransport`：自动处理向端点 `POST` JSON-RPC 2.0 请求后服务端返回的 `application/json` 或 `text/event-stream` 双响应模式，并自动维护 `Mcp-Session-Id` 会话头 |
| **HTTP + SSE**（传统远程 MCP） | `SSE` | 对应官方 `HttpClientSseClientTransport`：自动建立 `GET` SSE 长连接，监听 `endpoint` 事件解析消息投递地址，再向该地址 `POST` JSON-RPC 请求并按请求 `id` 异步匹配响应 |

### URL 拆分与动态鉴权注入
- **单一 `endpoint_url` 兼容拆分**：数据库 `mcp_server.endpoint_url` 仍保持让管理员填写完整 URL（如 `https://mcp.internal.com/api/mcp` 或 `http://localhost:8000/sse?env=dev`）。平台封装 `McpEndpointUriParser` 将其拆分为 `baseUri`（`scheme://host[:port]`）与 `endpointPath`（`path[?query]`），分别传入对应 Transport Builder 的 `.builder(baseUri)` 与 `.endpoint(...)` / `.sseEndpoint(...)`。
- **动态鉴权头注入**：通过 Transport Builder 的 `.httpRequestCustomizer(...)` 在每次发出 HTTP 请求时动态注入 AES-GCM 解密后的 `auth_headers`（严禁在日志或异常中打印明文凭据）。

> **一期明确不做**：本地子进程 `stdio` 传输（避免在 Java 服务端管理 Node/Python 子进程及宿主机安全风险）。

---

## 2. 标准 MCP 协议交互与客户端生命周期

Maven 依赖统一引入 `io.modelcontextprotocol.sdk:mcp-bom:2.2.1` 与 `io.modelcontextprotocol.sdk:mcp`（默认包含 `mcp-core` + `mcp-json-jackson3`）。业务层统一使用同步阻塞门面 **`McpSyncClient`** 配合 Java 25 虚拟线程执行：

1. **握手初始化（`initialize`）**
   - 调用 `client.initialize()`，由 SDK 自动完成 `initialize` 请求与 `notifications/initialized` 通知（声明 `clientInfo: new McpSchema.Implementation("AgentFoundry", "1.0.0")`）。
2. **发现工具列表（`tools/list`）**
   - 通过 `client.listTools(cursor)` 循环翻页直至 `nextCursor` 为空，拉全 `McpSchema.Tool` 列表并提取 `name`、`description`、`inputSchema`（标准 JSON Schema）。
   - 管理后台点击「同步工具」时，将结果序列化写入 `mcp_server.cached_tools_json` 并更新 `sync_status` 与 `last_synced_at`。
3. **执行工具调用（`tools/call`）**
   - 调用 `client.callTool(new McpSchema.CallToolRequest(originalToolName, parsedArgsMap))`。
   - 聚合返回的 `content()`（一期重点提取 `McpSchema.TextContent` 文本块；若返回图片/资源等非文本块，转为可读占位说明如 `[返回了非文本资源: type/mimeType]`）。
   - 检查 `Boolean.TRUE.equals(result.isError())` 标志，如为 `true` 则作为工具错误结果回传给模型。
4. **客户端生命周期管理（`McpClientManager`）**
   - 由平台自研 `McpClientManager` 按 `mcp_server.id` 与配置指纹（`transport_type`、`endpoint_url`、`auth_headers_encrypted`、`timeout_seconds`）管理 `McpSyncClient` 实例。
   - 当管理端修改配置、禁用/删除 MCP Server 或应用停机时，主动调用 `client.closeGracefully()` 安全释放底层连接与会话。

---

## 3. 多 MCP 工具命名空间与防重名路由

一个 Agent 可能同时绑定多个 MCP Server（例如 `crm-mcp` 和 `erp-mcp`），两者很可能都暴露了名为 `search_order` 的工具。为避免大模型调用时发生歧义或路由冲突：

- **暴露给模型的工具名编码规则**：
  - 统一生成稳定且符合 OpenAI / Anthropic 工具名正则（`^[a-zA-Z0-9_-]{1,64}$`）的唯一名称：
    `mcp_{serverId}__{sanitizedToolName}`（若超长则保留前缀 + 短哈希截断至 64 字符内）。
- **反向路由与白名单过滤**：
  - 每次 `AgentRun` 启动时，构建本次 Run 专属的 `ToolRegistry`（`exposedName -> (McpServerConfig, originalToolName, inputSchema)`），同时应用 `agent_mcp_binding.allowed_tools_json` 白名单过滤。仅数据库 `NULL` 允许全部已同步工具，`[]` 或无效数据均禁用该绑定的全部工具。管理端回显与运行时采用相同的解析规则。
  - 模型发起 `tool_call` 时，`ToolRegistry` 精准还原出目标 `mcp_server` 和原始 `originalToolName`，完全消除重名冲突。
  - 展示给飞书/Web 用户的进度文案优先使用易读名称（如 `crm-mcp / search_order`）。

---

## 4. 超大返回值截断与容错（一期策略）

MCP 工具（如查日志、查工单列表、查文档）经常返回数万字符的 JSON，直接灌入上下文会导致 Token 暴涨甚至超出模型窗口。一期采用**简单确定性的字符截断策略**：

1. **截断规则**：
   - 上限由 `agent.tool_result_max_chars` 控制（默认 `8000` 字符）。
   - 若返回文本长度 `<= maxChars`，原样返回。
   - 若超过上限，保留前 `maxChars` 个字符（注意避免在 UTF-16 代理对中间切断 emoji），并在末尾拼接明确提示：
     ```text
     \n\n...[工具返回内容过长已截断：原始长度 42310 字符，仅展示前 8000 字符]
     ```
2. **超时与异常处理**：
   - 每次 `tools/call` 通过 `McpClient.sync(transport).requestTimeout(Duration.ofSeconds(timeoutSeconds))` 强制应用 `mcp_server.timeout_seconds`（默认 30s），并与本次 Run 的 `CancellationToken` 联动（取消时中断虚拟线程等待并关闭/释放本次在途调用）。
   - `McpClientManager` 在调用异常时淘汰对应的失效客户端，后续调用可重新建连。当前请求不自动重发。`McpToolRouter` 返回执行结果未知的提示，日志仅记录服务 ID、工具名和异常类型。模型另行发起的调用仍需工具端幂等保护。
   - 连接失败、鉴权失败（401/403）、超时或 `McpError` 均捕获脱敏并转为结构化错误文本（`isError=true`）回填给模型，不击穿 Agent Loop。
3. **后续专项演进（二期预留）**：
   - 将来可在不改变 `ToolResult` 接口的前提下，将截断器升级为“按结构化 JSON 裁剪 / 超大内容存临时缓冲区并提供分页读取工具 / 小模型前置摘要”。
