# AgentFoundry 架构与演进

平台面向单家企业。控制台和 Agent 运行时共用一个 Java 进程，由 Spring Boot [同端口提供页面和 API](deployment.md#托管静态页面与流式接口)。

## 为什么只运行一个实例

[登录 Session](decisions/0001-login-session.md)、会话队列、渠道连接和在途取消令牌都保存在进程内。数据库能去重入站消息，却无法协调多个进程对同一会话的并发写入。升级时先停旧实例。

[知识库后台任务](../src/main/java/com/agentfoundry/knowledge/KnowledgeIndexWorker.java)也按单实例设计。启动时会将所有处理中的任务[重新排队](../src/main/resources/mapper/KnowledgeIndexMapper.xml)。第二个实例可能重复处理在途任务，还可能无法访问第一个实例保存的原件。

未来扩展到多实例前需支持跨实例登录和撤销、同一会话串行执行、飞书连接与积压补跑的唯一归属、取消请求路由、后台任务接管和原件共享。仅靠负载均衡或会话粘性无法保证这些约束。

## 模块边界

后端采用按限界上下文竖切的模块化单体架构（详见[架构决策 0003](decisions/0003-bounded-context-modular-monolith.md) 与[代码地图](code-map.md)）。每个有状态上下文独占自身的数据表与包级私有 `@Mapper`，SQL 不跨上下文访问表；跨上下文协作统一经公开批量目录、依赖倒置 SPI 或 Spring 事务事件完成，全库依赖保持严格无环 DAG，并由 [ArchitectureBoundaryTest](../src/test/java/com/agentfoundry/ArchitectureBoundaryTest.java) 在测试期守护。

对话执行采用[包级 SDK 边界](decisions/0004-runtime-sdk.md)，与平台共用一个 Maven 工程。下图只画主链路的编译依赖，箭头指向被使用的包。模型和工具的实现通过接口注入。

```mermaid
flowchart LR
    IM[channel / playground] --> S[session]
    S --> A[assembly]
    A --> Config[agent]
    A --> SK[skill]
    Config --> SK
    A --> KB[knowledge]
    A --> MCP[mcp]
    A --> L[llm]
    KB --> L
    L --> P[model]
    A --> R[runtime.AgentRuntime]
    R --> I[runtime.internal]
    I --> API[runtime.api]
    A --> API
    P --> API
    L --> API
    MCP --> API
    S --> API
```

| 模块 | 职责与边界 |
| --- | --- |
| [飞书渠道](design/channel-feishu.md#连接与入站) | 管理渠道配置、连接生命周期与收件箱去重，经 [ChannelEventBridge](../src/main/java/com/agentfoundry/channel/ChannelEventBridge.java) 将执行事件脱敏后转发给 [StreamingReplySink](../src/main/java/com/agentfoundry/channel/StreamingReplySink.java) 更新飞书卡片。[ChannelConnection](../src/main/java/com/agentfoundry/channel/ChannelConnection.java) 在草稿发布时传递连接归属检查，`channel.feishu` 仅依赖 `channel` 核心契约。 |
| [Playground](business-rules.md#playground-归属) | 无直接持久化依赖。按登录用户校验会话归属，通过 [PlaygroundSessionStore](../src/main/java/com/agentfoundry/session/PlaygroundSessionStore.java)、[MessageDispatcher](../src/main/java/com/agentfoundry/session/MessageDispatcher.java) 和 [PlaygroundRunCanceller](../src/main/java/com/agentfoundry/session/PlaygroundRunCanceller.java) 管理会话与流式对话。 |
| [会话调度](design/agent-runtime.md#会话与上下文) | `session` 管理归属、排队、历史回放、取消和落库。通过 `assembly` 校验准入，出队后取得本轮执行入口。 |
| [运行装配](design/agent-runtime.md#装配与执行) | `assembly` 读取 Agent 配置，取得已绑定的对话模型，将知识资料、获准工具与会话输入整理为一次运行的上下文。检索来源经独立回调交给 `session`。 |
| [执行内核](design/agent-runtime.md#步数与超时) | `runtime.api` 提供模型、工具、消息与事件契约。`AgentRuntime` 注入 `ChatModel`，内部循环负责推理、预算、工具协调和终态。内核不依赖 Spring、数据库、密钥或平台业务包。[脱敏测量](design/agent-runtime.md#脱敏运行测量)使用独立诊断日志，业务验收留在平台外。 |
| [模型配置与调用](design/agent-runtime.md#模型协议适配) | `llm` 校验模型、解密、绑定客户端并管理端点并发。`model` 实现对话和向量协议、流式解析与错误脱敏。知识库通过 `llm` 调用向量模型。 |
| [技能](design/skills.md) | `skill` 管理技能包和版本，通过绑定 SPI 复核授权。`agent` 管理绑定并读取技能目录，`assembly` 将加载和读取能力装配为本轮工具。 |
| [知识库](design/knowledge-base.md#agent-检索模式)与 [MCP](design/mcp-integration.md#工具权限) | 各自负责数据与授权。前者检索可用版本，后者维护工具注册表、参数校验与远程调用。两者都不控制推理步骤。 |

**控制台管理**　各有状态配置上下文（`auth`、`llm`、`mcp`、`knowledge`、`skill`、`agent`、`channel`）在各自包内聚合控制器、服务与持久化实现；`operation` 为纯内存的在途操作注册与取消模块，无持久化表；运行记录管理由 `session` 提供。管理员登录后可测试模型、同步 MCP 工具和管理知识库；飞书接收消息不依赖控制台登录。渠道配置提交后才切换连接，知识库索引任务使用[入队时的配置快照](design/knowledge-base.md#配置与重建)。

## 存储约定

业务数据与向量共用 [PostgreSQL](decisions/0002-postgresql.md)，上传原件[单独持久化并配套备份](deployment.md#知识库原件与备份)。表结构见 [Flyway 脚本](../src/main/resources/db/postgresql/)，无时区时间戳统一按 UTC 读写。

表间引用由应用维护，无物理外键。保存绑定时通过目录锁定目标资源，删除时通过同步 SPI 让绑定所属域在同一事务内清理引用。改动 [Mapper](../src/main/resources/mapper/) 时须核对[删除保护](business-rules.md#配置与删除保护)、[会话与 Run 归属](business-rules.md#playground-归属)和[检索时的版本约束](design/knowledge-base.md#数据与索引)。

## 后续规划

以下方向待评估，排期以[当前迭代](iterations/current.md)为准。

- **接入与执行**　企微、钉钉、Slack、外部 CLI 执行器、上下文压缩、大结果处理和高风险工具人工确认。
- **文档连接器**　后续独立接入飞书知识库等外部来源，复用现有的文档处理流程。
- **调度与权限**　按规则分发消息、多 Agent 协作、集群调度与细粒度 RBAC。

多租户、本地 `stdio` MCP 和群聊静默旁听均不在 MVP 范围内。
