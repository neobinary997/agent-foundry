# 模型网关

新增协议时实现 [LlmClient](../../src/main/java/com/agentfoundry/gateway/LlmClient.java)，统一输出流式增量和最终结果。复用[共享客户端](../../src/main/java/com/agentfoundry/config/OkHttpConfig.java)，避免为每次请求创建连接池。

## 协议兼容边界

| 客户端 | 改动时要保持的行为 |
| --- | --- |
| [OpenAI 兼容](../../src/main/java/com/agentfoundry/gateway/OpenAiCompatibleLlmClient.java) | 同一轮可能交错返回多个工具调用，按 `index` 拼接参数。思考和正文分别转发，允许兼容端点缺少用量字段 |
| [Anthropic Messages](../../src/main/java/com/agentfoundry/gateway/AnthropicLlmClient.java) | 按内容块索引拼接工具输入。连续的工具结果合入同一条用户消息，保留调用 ID 与错误标志。请求必须带输出上限 |

兼容端点可能已包含版本或完整路径，统一用 [LlmUrlUtils](../../src/main/java/com/agentfoundry/gateway/LlmUrlUtils.java) 处理，避免重复拼接。

## 流结束与失败

两种客户端都接受未收到结束标记的正常关闭。即使触发 `onClosed`，累积结果仍可能不完整。排查截断时核对 OpenAI 的 `[DONE]` 或 Anthropic 的 `message_stop`。

连接或解析失败应返回脱敏错误。取消时释放当前事件源。[重试与取消](agent-runtime.md#重试与取消)由执行器协调，网关不能独立重放请求。

改动协议时用 [MockWebServer 测试](../../src/test/java/com/agentfoundry/gateway/)验证交错分片、思考与正文、工具结果回填、错误脱敏和取消。
