# AgentFoundry MySQL 数据结构

[Flyway 迁移目录](../backend/src/main/resources/db/migration/)保存完整 DDL。[V1 初始化脚本](../backend/src/main/resources/db/migration/V1__init.sql)创建 10 张业务表。[V2 认证与归属](../backend/src/main/resources/db/migration/V2__auth_and_playground_ownership.sql)新增 2 张表并扩展会话和运行表。新增迁移按 `V{n}__{desc}.sql` 命名。

MySQL 8.x 使用 InnoDB、`utf8mb4` 和 `utf8mb4_0900_ai_ci`。主键为自增 `BIGINT UNSIGNED`，时间字段为 `DATETIME(3)`，建议按 UTC 存储。下图表示应用层引用关系，数据库不设物理外键。

## 1. 核心实体关系图（ER）

```mermaid
erDiagram
    llm_provider ||--o{ llm_model : "has"
    llm_model ||--o{ agent : "used_by"
    agent ||--o{ agent_mcp_binding : "binds"
    mcp_server ||--o{ agent_mcp_binding : "bound_to"
    agent |o--o{ channel : "bound_by"
    channel ||--o{ channel_inbound_message : "receives"
    channel |o--o{ chat_session : "creates"
    agent ||--o{ chat_session : "initial_agent"
    agent ||--o{ agent_run : "executes"
    chat_session ||--o{ chat_message : "contains"
    chat_session |o--o{ agent_run : "tracks"
    sys_user |o--o{ sys_login_log : "identified_account"
    sys_user |o--o{ chat_session : "owns_playground_session"
    sys_user |o--o{ agent_run : "owns_playground_run"
    agent_run |o--o{ chat_message : "produces"
    channel_inbound_message |o--o| agent_run : "triggers"
```

## 2. 表与关键约束

| 表 | 用途与约束 |
| --- | --- |
| `llm_provider` | 厂商名唯一。保存协议、服务地址和连接配置 |
| `llm_model` | `(provider_id, model_code)` 联合唯一 |
| `mcp_server` | 服务名唯一。`cached_tools_json` 保存最近同步的工具定义 |
| `agent` | 名称唯一。`model_id` 在数据库中可空，[执行器要求](business-rules.md#配置与删除保护)由应用层校验 |
| `agent_mcp_binding` | 每对 `(agent_id, mcp_server_id)` 只允许一条记录。`allowed_tools_json` 的空值与空数组含义见[工具权限](design/mcp-integration.md#工具权限) |
| `channel` | 渠道名唯一，允许 `agent_id` 为空。启用配置和实际连接状态分别记录 |
| `channel_inbound_message` | 通过 `(channel_id, external_message_id)` 唯一索引去重。原始 `session_key` 的用途见[换绑历史会话](business-rules.md#飞书换绑后的历史会话)。`bound_agent_id` 记录分派对象，`run_id` 关联运行，`status_reason` 记录状态或发送说明 |
| `chat_session` | `session_key` 全局唯一。Playground 的 `channel_id` 为空，按 `(owner_user_id, agent_id, last_active_at, id)` 查本人会话。飞书执行会话键包含 Agent ID |
| `agent_run` | 每次运行记录所属会话、实际 Agent、模型、状态、步数、工具次数、用量和耗时。独立保存 `owner_user_id`，按 `(owner_user_id, id)` 查本人运行。删除会话后保留原 `session_id` 与归属 |
| `chat_message` | 按会话保存 `USER`、`ASSISTANT` 和 `TOOL`。工具调用与结果按调用 ID 配对 |
| `sys_user` | `username` 唯一，`display_name` 与消息发送人名同为 64 字符。`password_hash` 仅存 BCrypt 哈希。`(role, enabled)` 支持管理权限检查。`must_change_password` 默认开启，`failed_login_count` 初始为 0，`locked_until`、`last_login_at` 初始为空 |
| `sys_login_log` | 记录[认证事件](design/console-auth.md#登录事件)。未知账号的 `user_id` 为空，保留 `username` 快照。按 `created_at DESC, id DESC` 排序，另有分别以 `user_id`、`username`、`result` 开头的同序索引 |

### V2 升级与归属

空库顺序执行 V1、V2，已有 V1 的实例只追加 V2。迁移不创建初始账号，不更新历史数据。两张表新增的 `owner_user_id` 都允许为空，兼容旧版显式列写入。飞书和旧版 Playground 记录保持空值，不从发送人或会话键推算属主。新写入和读取按[私有会话规则](business-rules.md#playground-归属)执行。

V2 只提供存储结构。回退旧程序前须关闭外部访问，保留新增表、列和迁移记录。旧程序没有归属校验，回退期间写入的 Playground 数据也将缺少属主。

## 3. 排查数据时的注意事项

- **消息与运行**　通过 `channel_inbound_message.run_id` 核对[运行与送达差异](design/channel-feishu.md#发送失败与排查)。积压消息可能还没有 Run。
- **历史与归属**　模型上下文按会话读取，执行归属按 `agent_run.agent_id` 核对。参见[飞书换绑后的历史会话](./business-rules.md#飞书换绑后的历史会话)和[上下文加载规则](design/agent-runtime.md#会话与上下文)。
- **凭据**　`llm_provider.api_key_encrypted`、`llm_provider.extra_headers_enc`、`mcp_server.auth_headers_encrypted`、`channel.config_encrypted` 由 [CryptoService](../backend/src/main/java/com/agentfoundry/common/crypto/CryptoService.java) 加密。恢复同一数据库时必须沿用原主密钥。
