# 会话调度与 Agent 执行

## 会话与上下文

同一[会话键](../business-rules.md#消息触发与会话隔离)按入队顺序串行执行，不同键可以并发。上轮结束后、本轮用户消息写入前加载历史，避免遗漏上轮回答或重复本轮输入。

- 执行队列满时 Run 记为 `FAILED`，错误码为 `QUEUE_FULL`。容量与空闲回收见 [SessionSerialExecutor](../../src/main/java/com/agentfoundry/session/SessionSerialExecutor.java)。
- [历史窗口](../../src/main/java/com/agentfoundry/session/SessionContextLoader.java)按消息条数截取，从窗口内首条用户消息开始回放。先排除[内置检索调用及其结果](knowledge-base.md#历史与运行记录)，再检查同一步的 MCP 调用。结果齐全时保留整组，缺失时只保留非空的助手正文。孤立的工具结果一律跳过。

知识库检索计入执行总超时。[自动检索](knowledge-base.md#agent-检索模式)发生在首次推理前。[工具检索](knowledge-base.md#内置检索工具)进入现有工具循环，模型可以根据历史消息和其他工具的结果决定查询内容。两种模式共用下述步数与取消规则。

## 步数与超时

每轮模型推理计一步，包括最终回答。同轮多个工具调用按返回顺序串行处理，和模型请求重试一样不额外计步。最后一轮仍要求调用工具时，工具照常执行，随后以 `MAX_STEPS_EXCEEDED` 结束。**达到步数上限不代表工具没有执行。**

执行总超时从进入 [NativeAgentExecutor](../../src/main/java/com/agentfoundry/runtime/NativeAgentExecutor.java) 起算，排队和准备上下文不计入。单次工具超时按[工具失败](mcp-integration.md#失败与截断)处理，执行总超时则终止 Run 并记录 `TIMEOUT`。

## 重试与取消

- 模型请求仅在错误可重试、尚未发出思考或正文增量且未取消时，最多重试两次。已展示的输出无法撤回，流中断后不可静默重放。
- Playground 停止生成时断开 SSE，已有 Run ID 时另发取消请求。断开输出无法证明后端已经停止。取消生效时 Run 为 `FAILED`，事件错误码为 `CANCELLED`。查运行记录确认终态，远端工具或计费仍可能继续。
- 调度异常要通知客户端，即使落库失败也要发出 `run_failed`。会话活跃时间更新失败不能改写已完成的 Run。

## 扩展执行器

新增 [AgentExecutor](../../src/main/java/com/agentfoundry/runtime/AgentExecutor.java) 时复用 [AgentEvent](../../src/main/java/com/agentfoundry/runtime/AgentEvent.java) 和取消机制。外部执行器须隔离工作目录、限制工具与参数，不得继承数据库凭据和主密钥。

验证入口见[会话测试](../../src/test/java/com/agentfoundry/session/)和[执行器测试](../../src/test/java/com/agentfoundry/runtime/NativeAgentExecutorTest.java)。
