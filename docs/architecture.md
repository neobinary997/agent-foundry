# AgentFoundry 架构与演进

AgentFoundry 面向单家企业，以一个 Java 进程管理多个 Agent。管理端和运行时共用 MySQL。MVP 已交付的功能见 [README](../README.md#当前状态)，目标环境按[发布检查清单](deployment.md#开放入口前的检查)验收。

## 为什么只运行一个实例

会话队列、渠道连接和在途取消令牌都保存在进程内。数据库能去重入站消息，却无法协调多个进程对同一会话的并发写入。升级时先停旧实例。多实例部署前需解决会话互斥、连接归属和中断恢复。

## 模块边界

```mermaid
flowchart LR
    Auth[控制台登录] --> DB
    Auth --> Admin
    Auth --> Web
    Admin[管理 API] --> DB[(MySQL)]
    IM[飞书渠道] --> Session[会话调度]
    Web[Playground] --> Session
    Session --> Runtime[Agent 执行器]
    Runtime --> Gateway[模型网关]
    Runtime --> MCP[远程 MCP]
    IM --> DB
    Session --> DB
    Runtime --> DB
```

- **控制台身份**　[认证模块](../backend/src/main/java/com/agentfoundry/auth/)通过 Spring Security 管理[进程内登录会话](decisions/0001-login-session.md)，按[接口契约](design/console-auth.md)发布登录和退出事件。飞书回调和 Agent 对话独立于控制台登录状态。
- **管理与运行**　管理端维护配置。已排队任务在执行前会重新读取配置，因此编辑可能影响尚未开始的任务。切换渠道连接要等配置事务提交，避免使用已回滚的凭据。
- **渠道与会话**　[渠道适配器](../backend/src/main/java/com/agentfoundry/channel/ChannelAdapter.java)隔离 IM 协议和送达状态。Playground 与飞书共用会话调度和事件契约。增加渠道时，触发和显示策略留在适配层。
- **执行与协议**　[执行器](design/agent-runtime.md)决定下一步动作。[模型网关](design/model-gateway.md)处理厂商协议差异，[MCP 客户端](design/mcp-integration.md)处理远程工具。保持轻量协议适配，避免引入接管执行循环的框架。

## 后续规划

- **二期**　完善账号管理、登录日志与 Playground 用户隔离，评估企微、钉钉、Slack、外部 CLI 执行器、上下文压缩、大结果处理和高风险工具人工确认。
- **三期**　评估按规则分发消息、多 Agent 协作、集群调度与细粒度 RBAC。

多租户、本地 `stdio` MCP 和群聊静默旁听均不在 MVP 范围内。
