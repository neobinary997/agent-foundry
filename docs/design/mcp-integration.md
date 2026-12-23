# 远程 MCP 与工具权限

## 连接与同步

使用官方 Java SDK 接入远程 `STREAMABLE_HTTP` 和 `SSE`。本地 `stdio` 会引入宿主机子进程和权限管理，当前不支持。端点路径及查询参数由 [McpEndpointUriParser](../../backend/src/main/java/com/agentfoundry/mcp/McpEndpointUriParser.java) 统一处理。

- 管理端的**测试连接并同步工具**使用独立客户端。每次最多读取 50 页，即使仍有后续页也会返回已取得的工具。同步成功不保证工具列表完整。
- 正式调用复用连接。配置变化、停用、删除或停机时通过 [McpClientManager](../../backend/src/main/java/com/agentfoundry/mcp/McpClientManager.java) 失效并关闭旧客户端，避免继续使用过期授权。

## 工具权限

工具按服务绑定。模型须支持工具，服务须启用。当前没有人工审批，优先接入只读工具和可安全重复执行的操作。

| [白名单](../../backend/src/main/java/com/agentfoundry/mcp/ToolAllowlist.java) | 授权范围 |
| --- | --- |
| SQL `NULL` | 全部已同步工具，包括未来同步新增的工具 |
| 有效名称列表 | 仅列表中已同步的工具 |
| 空数组或无效数据 | 保留绑定，禁用全部工具 |

管理端回显和运行时必须使用同一解析规则，避免编辑后扩大权限。多个服务可能暴露同名工具，模型使用[带服务标识的名称](../../backend/src/main/java/com/agentfoundry/mcp/ToolNamespaceCodec.java)，调用由本轮注册表反查。展示名不能用于路由。

## 失败与截断

断连时远端可能已执行操作。淘汰失效连接，禁止自动重发同一次调用。超时、参数错误和远端失败通过 `ToolExecutionResult` 的 `isError` 回填。模型仍可能发起新调用，写入工具需自行保证幂等。

[截断器](../../backend/src/main/java/com/agentfoundry/mcp/ToolResultTruncator.java)按 UTF-16 代码单元保留前缀，避开代理对边界，另附原始和保留长度。该限制无法保证 Token 用量，也无法保证截断后的 JSON 可解析。

验证入口见 [MCP 测试](../../backend/src/test/java/com/agentfoundry/mcp/)。
