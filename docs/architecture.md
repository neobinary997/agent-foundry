# AgentFoundry 架构与演进

平台面向单家企业。控制台和 Agent 运行时共用一个 Java 进程，由 Spring Boot [同端口提供页面和 API](deployment.md#托管静态页面与流式接口)。

## 为什么只运行一个实例

[登录 Session](decisions/0001-login-session.md)、会话队列、渠道连接和在途取消令牌都保存在进程内。数据库能去重入站消息，却无法协调多个进程对同一会话的并发写入。升级时先停旧实例。

[知识库后台任务](../src/main/java/com/agentfoundry/knowledge/indexing/KnowledgeIndexWorker.java)也按单实例设计。启动时会将所有处理中的任务[重新排队](../src/main/resources/mapper/KnowledgeIndexMapper.xml)。第二个实例可能重复处理在途任务，还可能无法访问第一个实例保存的原件。

未来扩展到多实例前需支持跨实例登录和撤销、同一会话串行执行、飞书连接与积压补跑的唯一归属、取消请求路由、后台任务接管和原件共享。仅靠负载均衡或会话粘性无法保证这些约束。

## 模块边界

飞书和 Playground 共用一套对话流程。实线表示对话主流程，虚线表示按需检索知识库或调用远程工具。

```mermaid
flowchart LR
    Feishu([飞书渠道]) --> Session[会话调度]
    Web([Playground]) --> Session
    Session --> Agent[Agent 执行器]
    Agent -.-> Knowledge[知识库检索]
    Agent --> Gateway[模型网关]
    Agent -.-> MCP[远程 MCP 工具]
    style Agent stroke-width:3px
```

| 模块 | 职责与边界 |
| --- | --- |
| [飞书渠道](design/channel-feishu.md#连接与入站) | 投递前将消息写入收件箱并去重，经 [ChannelEventBridge](../src/main/java/com/agentfoundry/channel/ChannelEventBridge.java) 将执行事件脱敏后转发给 [StreamingReplySink](../src/main/java/com/agentfoundry/channel/StreamingReplySink.java) 更新飞书卡片。具体 IM 实现只依赖 `channel` 契约。 |
| [Playground](business-rules.md#playground-归属) | 按登录用户校验会话归属，通过 [MessageDispatcher](../src/main/java/com/agentfoundry/session/MessageDispatcher.java) 和 [PlaygroundRunCanceller](../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java) 发起和取消对话，经 SSE 向浏览器推送执行事件。 |
| [会话调度](design/agent-runtime.md#会话与上下文) | 对外仅暴露 [MessageDispatcher](../src/main/java/com/agentfoundry/session/MessageDispatcher.java)、[InboundMessage](../src/main/java/com/agentfoundry/session/InboundMessage.java) 与 [DispatchHandle](../src/main/java/com/agentfoundry/session/DispatchHandle.java) 契约，内部负责会话键归属和同会话串行执行。消息出队时读取最新配置、加载历史，按[工具权限](design/mcp-integration.md#工具权限)确定本轮可用的 MCP 工具。 |
| [Agent 执行器](design/agent-runtime.md#步数与超时) | 控制推理、检索和工具调用。[知识库检索](design/knowledge-base.md#agent-检索模式)独立于 MCP，自动检索和工具检索都由执行器调度。 |
| [模型网关](design/agent-runtime.md#模型网关) | 负责对话和向量模型的协议转换，不访问数据库，也不决定下一步动作。 |

各层单向依赖边界由 [ArchitectureBoundaryTest](../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) 在测试期守护。

**控制台管理**　管理员登录后可测试模型、同步 MCP 工具和管理知识库。飞书接收消息不依赖控制台登录。渠道配置提交后才切换连接，知识库索引任务使用[入队时的配置快照](design/knowledge-base.md#配置与重建)。

## 存储约定

业务数据与向量共用 [PostgreSQL](decisions/0002-postgresql.md)，上传原件[单独持久化并配套备份](deployment.md#知识库原件与备份)。表结构见 [Flyway 脚本](../src/main/resources/db/postgresql/)，无时区时间戳统一按 UTC 读写。

表间引用由应用维护，无物理外键。改动 [Mapper](../src/main/resources/mapper/) 时须核对[删除保护](business-rules.md#配置与删除保护)、[会话与 Run 归属](business-rules.md#playground-归属)和[检索时的版本约束](design/knowledge-base.md#数据与索引)。

## 后续规划

以下方向待评估，排期以[当前迭代](iterations/current.md)为准。

- **接入与执行**　企微、钉钉、Slack、外部 CLI 执行器、上下文压缩、大结果处理和高风险工具人工确认。
- **文档连接器**　后续独立接入飞书知识库等外部来源，复用现有的文档处理流程。
- **调度与权限**　按规则分发消息、多 Agent 协作、集群调度与细粒度 RBAC。

多租户、本地 `stdio` MCP 和群聊静默旁听均不在 MVP 范围内。
