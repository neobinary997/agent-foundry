# AgentFoundry 架构与演进

平台面向单家企业。控制台和 Agent 运行时共用一个 Java 进程，由 Spring Boot [同端口提供页面和 API](deployment.md#托管静态页面与流式接口)。

## 为什么只运行一个实例

[登录 Session](decisions/0001-login-session.md)、会话队列、渠道连接和在途取消令牌都保存在进程内。数据库能去重入站消息，却无法协调多个进程对同一会话的并发写入。升级时先停旧实例。

[知识库后台任务](../src/main/java/com/agentfoundry/knowledge/indexing/KnowledgeIndexWorker.java)也按单实例设计。启动时会将所有处理中的任务[重新排队](../src/main/resources/mapper/KnowledgeIndexMapper.xml)。第二个实例可能重复处理在途任务，还可能无法访问第一个实例保存的原件。

未来扩展到多实例前需支持跨实例登录和撤销、同一会话串行执行、飞书连接与积压补跑的唯一归属、取消请求路由、后台任务接管和原件共享。仅靠负载均衡或会话粘性无法保证这些约束。

## 模块边界

```mermaid
flowchart LR
    Auth[控制台登录] --> DB
    Auth --> Admin
    Auth --> Web
    Admin[管理 API] --> DB[(PostgreSQL)]
    IM[飞书渠道] --> Session[会话调度]
    Web[Playground] --> Session
    Session --> Runtime[Agent 执行器]
    Runtime --> Gateway[模型网关]
    Session -->|注册可用工具| MCP[MCP 客户端与工具路由]
    Runtime -->|调用工具| MCP
    Admin -->|测试模型| Gateway
    Admin -->|同步工具| MCP
    Admin --> Knowledge[知识库]
    Runtime --> Knowledge
    Knowledge --> Gateway
    Knowledge --> DB
    Knowledge --> Files[原件目录]
    IM --> DB
    Session --> DB
    Runtime --> DB
    MCP --> DB
```

- **消息与执行**　[渠道适配器](../src/main/java/com/agentfoundry/channel/ChannelAdapter.java)负责协议和送达。飞书与 Playground 共用[会话调度与执行器](design/agent-runtime.md)，执行器决定下一步动作，[网关](design/agent-runtime.md#模型网关)只处理模型协议。
- **配置生效**　[会话调度器](../src/main/java/com/agentfoundry/session/SessionDispatcher.java)在消息出队时读取 Agent、模型和厂商配置，按[工具权限](design/mcp-integration.md#工具权限)建立本轮注册表。知识库索引任务使用[入队时的配置快照](design/knowledge-base.md#配置与重建)。切换渠道连接要等配置事务提交，避免使用已回滚的凭据。

## 存储约定

业务数据与向量共用 [PostgreSQL](decisions/0002-postgresql.md)，上传原件[单独持久化并配套备份](deployment.md#知识库原件与备份)。表结构见 [Flyway 脚本](../src/main/resources/db/postgresql/)，无时区时间戳统一按 UTC 读写。

表间引用由应用维护，无物理外键。改动 [Mapper](../src/main/resources/mapper/) 时须核对[删除保护](business-rules.md#配置与删除保护)、[会话与 Run 归属](business-rules.md#playground-归属)和[检索时的版本约束](design/knowledge-base.md#数据与索引)。

## 后续规划

以下方向待评估，排期以[当前迭代](iterations/current.md)为准。

- **接入与执行**　企微、钉钉、Slack、外部 CLI 执行器、上下文压缩、大结果处理和高风险工具人工确认。
- **文档连接器**　后续独立接入飞书知识库等外部来源，复用现有的文档处理流程。
- **调度与权限**　按规则分发消息、多 Agent 协作、集群调度与细粒度 RBAC。

多租户、本地 `stdio` MCP 和群聊静默旁听均不在 MVP 范围内。
