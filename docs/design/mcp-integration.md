# 远程 MCP 与工具权限

## 连接与同步

支持远程 `STREAMABLE_HTTP` 和 `SSE`。本地 `stdio` 涉及宿主机子进程和权限管理，当前不支持。

- **端点 URL（含查询参数）明文保存，服务列表会显示完整地址。** 请将凭据填入[请求头](../../frontend/src/pages/McpServersPage.tsx)，保存后加密存储，编辑时同名请求头留空保留原值。新建时顶部 JSON 会显示新填的值，分享配置前先移除凭据。
- 管理端的**测试连接并同步工具**使用独立客户端，支持在途取消（通过 [OperationRegistry](../../src/main/java/com/agentfoundry/operation/OperationRegistry.java) 与 [OperationAdminController](../../src/main/java/com/agentfoundry/operation/OperationAdminController.java)）。[同步成功](../../src/main/java/com/agentfoundry/mcp/McpServerAdminService.java)后用已取得的工具覆盖缓存，达到分页上限时列表可能不完整。同步失败或仅编辑服务配置都会保留原列表。更换端点或授权后，应重新同步并核对白名单。
- 正式调用[复用连接](../../src/main/java/com/agentfoundry/mcp/McpClientManager.java)。配置变更、同步成功、停用、删除或停机时关闭旧客户端。运行中的 Run 已持有本轮工具配置，关闭连接不能保证立即撤销其调用权限。
- 同一服务及配置的并发调用共享一次初始化。取消单个等待者只结束该调用，配置失效后迟到的客户端会被关闭。正式调用按服务和进程限制并发，等待占用 Run 总时限。连续只读工具的完成事件按实际完成顺序发送，结果按原调用顺序写入历史和模型上下文。

## 工具权限

[装配层](../../src/main/java/com/agentfoundry/assembly/ToolAssembler.java)按本轮注册表生成可调用工具，向内核提供定义、执行目标、超时与只读标记。工具按服务绑定。模型须支持工具，服务须启用。当前没有人工审批，优先接入只读工具和可安全重复执行的操作。

| [白名单](../../src/main/java/com/agentfoundry/mcp/ToolAllowlist.java) | 授权范围 |
| --- | --- |
| SQL `NULL` | 全部已同步工具，包括未来同步新增的工具 |
| 有效名称列表 | 仅列表中已同步的工具 |
| 空数组或无效数据 | 保留绑定，禁用全部工具 |

管理端回显和运行时必须使用同一解析规则，避免编辑后扩大权限。模型使用[带服务标识的名称](../../src/main/java/com/agentfoundry/mcp/ToolNamespaceCodec.java)，调用由[本轮注册表](../../src/main/java/com/agentfoundry/mcp/ToolRegistry.java)反查。发往模型的参数 Schema 会经 [ToolSchemaCompactor](../../src/main/java/com/agentfoundry/mcp/ToolSchemaCompactor.java) 剥离 `$schema` 等元字段及冗长校验正则以降低每步固定 Token 开销，本地前置校验仍使用完整原始 `inputSchema`。若多个工具编码后仍然同名，全部排除。展示名不能用于路由。[内置知识库检索](knowledge-base.md#内置检索工具)独立授权，不受 MCP 白名单控制。

[每轮装配](../../src/main/java/com/agentfoundry/assembly/RunContextBuilder.java)将历史 MCP 工具名与本轮注册表对照。已删除、停用、解绑、白名单不允许、同步列表缺失、名称冲突或模型不支持时，系统提示词按工具说明当前不可用的原因，提醒模型历史结果可能过期，影响当前任务时再向用户解释。判断基于本地配置及同步缓存，不额外探测远端。

[回放历史](agent-runtime.md#会话与上下文)不授予调用权限。删除、解绑或收紧工具白名单后，原会话仍能在历史窗口和上下文预算内使用已保存的参数与结果。仅当前绑定且获准的工具可以执行。已移除的服务只按 ID 批量查询是否存在，不加载其凭据。

## 失败与截断

断连时远端可能已执行操作。淘汰失效连接，禁止自动重发同一次调用。超时、参数错误和远端失败通过 `ToolExecutionResult` 的 `isError` 回填。模型仍可能发起新调用，写入工具需自行保证幂等。

[结果截断](../../src/main/java/com/agentfoundry/mcp/ToolResultTruncator.java)按文本长度限制上下文，不能保证 Token 用量。对顶层 JSON 数组或含主导列表字段的对象优先保留合法 JSON 与条数元信息，长文本与日志采用首尾保留截断；超过单次预算的结构化对象仍可能回退到文本截断。

验证入口见 [MCP 测试](../../src/test/java/com/agentfoundry/mcp/)。
