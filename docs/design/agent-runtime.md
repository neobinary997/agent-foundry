# 会话调度与 Agent 执行

## 会话与上下文

[会话键](../business-rules.md#消息触发与会话隔离)决定哪些请求共享历史。同键 FIFO 串行，不同键可以并发。必须等上轮结束后再加载历史，并在写入当前用户消息前读取，避免缺失上轮回答或重复本轮输入。

- 执行队列满时 Run 记为 `FAILED`，错误码为 `QUEUE_FULL`。容量与空闲回收见 [SessionSerialExecutor](../../backend/src/main/java/com/agentfoundry/session/SessionSerialExecutor.java)。
- [历史窗口](../../backend/src/main/java/com/agentfoundry/session/SessionContextLoader.java)按消息条数截取，可能切断工具调用。向模型发送前从窗口内首条用户消息开始，只保留结果齐全的工具调用组。缺失结果时可保留助手正文，跳过孤立工具结果。

## 步数与超时

每轮模型推理计一步，包括最终回答。同轮多个工具调用和模型请求重试不额外计步。最后一轮仍要求调用工具时，工具照常执行，随后以 `MAX_STEPS_EXCEEDED` 结束。**达到步数上限不代表工具没有执行。**

执行总超时从进入 [NativeAgentExecutor](../../backend/src/main/java/com/agentfoundry/runtime/NativeAgentExecutor.java) 起算，排队和准备上下文不计入。单次工具超时按[工具失败](mcp-integration.md#失败与截断)处理，执行总超时则终止 Run 并记录 `TIMEOUT`。

## 重试与取消

- 模型请求仅在错误可重试、尚未发出思考或正文增量且未取消时，最多重试两次。已展示的输出无法撤回，流中断后不可静默重放。
- Playground 停止生成时断开 SSE，已有 Run ID 时另发取消请求。断开输出无法证明后端已经停止。取消生效时 Run 为 `FAILED`，事件错误码为 `CANCELLED`。查运行记录确认终态，远端工具或计费仍可能继续。
- 调度异常要通知客户端，即使落库失败也要发出 `run_failed`。会话活跃时间更新失败不能改写已完成的 Run。

## 扩展执行器

新增 [AgentExecutor](../../backend/src/main/java/com/agentfoundry/runtime/AgentExecutor.java) 必须复用 [AgentEvent](../../backend/src/main/java/com/agentfoundry/runtime/AgentEvent.java) 和取消机制。未来接入 CLI 时隔离工作目录，限制可用工具与参数，禁止子进程继承数据库凭据和主密钥。

验证入口见[会话测试](../../backend/src/test/java/com/agentfoundry/session/)和[执行器测试](../../backend/src/test/java/com/agentfoundry/runtime/NativeAgentExecutorTest.java)。
