# AgentFoundry 架构与演进

平台面向单家企业，控制台与 Agent 运行时共用一个 Java 进程和一个 [PostgreSQL 数据库](decisions/0002-postgresql.md)。前端独立构建，发布时将静态文件放入工作目录的 `public/`，由 Spring Boot 在同一端口提供页面和 API。详见[静态页面与流式接口](deployment.md#托管静态页面与流式接口)。

## 为什么只运行一个实例

[登录 Session](decisions/0001-login-session.md)、会话队列、渠道连接和在途取消令牌都保存在进程内。数据库能去重入站消息，却无法协调多个进程对同一会话的并发写入。升级时先停旧实例。

未来扩展到多实例前需支持跨实例登录和撤销、同一会话串行执行、飞书连接与积压补跑的唯一归属、取消请求路由和故障接管。仅靠负载均衡或会话粘性无法保证这些约束。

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
    Runtime --> MCP[远程 MCP]
    Admin --> Knowledge[知识库]
    Runtime --> Knowledge
    Knowledge --> Gateway
    Knowledge --> DB
    Knowledge --> Files[原件目录]
    IM --> DB
    Session --> DB
    Runtime --> DB
```

- **身份与归属**　[登录会话](decisions/0001-login-session.md)管理控制台身份，退出不会删除业务对话。[Playground 数据按用户隔离](business-rules.md#playground-归属)，飞书回调独立于控制台登录。
- **配置生效**　排队中的任务执行前会重新读取配置。切换渠道连接要等配置事务提交，避免使用已回滚的凭据。
- **消息与执行**　[渠道适配器](../src/main/java/com/agentfoundry/channel/ChannelAdapter.java)负责协议和送达。飞书与 Playground 共用[会话调度与执行器](design/agent-runtime.md)，执行器决定下一步动作，网关只处理[模型协议](design/model-gateway.md)。
- **[知识库](design/knowledge-base.md)**　管理端负责手动上传和测试，执行器控制[检索时机与上下文注入](design/knowledge-base.md#运行时检索)。计划新增的内置检索工具由运行时直接调用知识库服务，与远程 MCP 分开路由。知识库通过[来源接口](design/knowledge-base.md#文档来源与原件存储)获取标准化文档，通过网关调用向量模型，通过 `VectorStore` 访问 pgvector。上传原件由 `FileStorage` 保存在本地磁盘。

## 后续规划

以下方向待评估，排期以[当前迭代](iterations/current.md)为准。

- **接入与执行**　企微、钉钉、Slack、外部 CLI 执行器、上下文压缩、大结果处理和高风险工具人工确认。
- **文档连接器**　后续独立接入飞书知识库等外部来源，复用现有的文档处理流程。
- **调度与权限**　按规则分发消息、多 Agent 协作、集群调度与细粒度 RBAC。

多租户、本地 `stdio` MCP 和群聊静默旁听均不在 MVP 范围内。
