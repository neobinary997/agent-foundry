# 模型网关

新增协议时实现 [LlmClient](../../src/main/java/com/agentfoundry/gateway/LlmClient.java)，统一输出流式增量和最终结果。复用[共享客户端](../../src/main/java/com/agentfoundry/config/OkHttpConfig.java)，避免为每次请求创建连接池。

## 向量模型

[EmbeddingClient](../../src/main/java/com/agentfoundry/gateway/EmbeddingClient.java) 独立处理非流式向量协议，按输入索引还原批量响应，支持取消。模型配置、凭据解析和维度核对由 [EmbeddingService](../../src/main/java/com/agentfoundry/knowledge/EmbeddingService.java) 负责。向量维度用于校验模型原生输出，不要求兼容端点支持自定义降维。使用规则见[知识库模型管理](knowledge-base.md#模型管理)。

## 协议兼容边界

| 客户端 | 改动时要保持的行为 |
| --- | --- |
| [OpenAI 兼容](../../src/main/java/com/agentfoundry/gateway/OpenAiCompatibleLlmClient.java) | 同一轮可能交错返回多个工具调用，按 `index` 拼接参数。思考和正文分别转发，允许兼容端点缺少用量字段 |
| [Anthropic Messages](../../src/main/java/com/agentfoundry/gateway/AnthropicLlmClient.java) | 按内容块索引拼接工具输入。连续的工具结果合入同一条用户消息，保留调用 ID 与错误标志。请求必须带输出上限 |

[LlmUrlUtils](../../src/main/java/com/agentfoundry/gateway/LlmUrlUtils.java) 识别以 `/v1` 结尾的地址和完整接口路径。OpenAI 兼容厂商的地址若以 `/chat/completions` 或 `/embeddings` 结尾，网关会按请求类型替换末尾路径。使用其他版本前缀时请填写完整接口路径，否则网关会额外追加 `/v1`。[厂商地址](../../src/main/java/com/agentfoundry/admin/dto/ProviderView.java)会在管理接口中返回，凭据请填入 API Key 或额外请求头。

## 流结束与失败

两种客户端都接受未收到结束标记的正常关闭。即使触发 `onClosed`，累积结果仍可能不完整。排查截断时核对 OpenAI 的 `[DONE]` 或 Anthropic 的 `message_stop`。

连接或解析失败应返回脱敏错误。取消时释放当前事件源。[重试与取消](agent-runtime.md#重试与取消)由执行器协调，网关不能独立重放请求。

改动协议时用 [MockWebServer 测试](../../src/test/java/com/agentfoundry/gateway/)验证交错分片、思考与正文、工具结果回填、错误脱敏和取消。
