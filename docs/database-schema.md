# AgentFoundry MySQL 数据库表结构设计

- **数据库版本**：MySQL 8.0+
- **字符集与排序规则**：`utf8mb4` / `utf8mb4_0900_ai_ci`
- **存储引擎**：`InnoDB`
- **迁移工具**：Flyway（所有变更通过 `backend/src/main/resources/db/migration/V{n}__{desc}.sql` 执行）
- **通用约定**：
  1. 主键统一使用 `BIGINT UNSIGNED AUTO_INCREMENT`（单机单体简单高效）。
  2. 时间字段统一使用 `DATETIME(3)`（推荐统一存 UTC 时间，前端按用户本地时区展示）。
  3. 业务表之间**不建物理外键约束**，由应用层保证引用完整性，通过普通索引加速查询。
  4. 所有敏感凭据字段（`_encrypted` 后缀）均使用 **AES-GCM** 加密后以 Base64 密文存储。

---

## 1. 核心实体关系图（ER）

```mermaid
erDiagram
    llm_provider ||--o{ llm_model : "has"
    llm_model ||--o{ agent : "used_by"
    agent ||--o{ agent_mcp_binding : "binds"
    mcp_server ||--o{ agent_mcp_binding : "bound_to"
    agent ||--o{ channel : "bound_by"
    channel ||--o{ channel_inbound_message : "receives"
    channel ||--o{ chat_session : "creates"
    agent ||--o{ chat_session : "serves"
    chat_session ||--o{ chat_message : "contains"
    chat_session ||--o{ agent_run : "tracks"
    agent_run ||--o{ chat_message : "produces"
    channel_inbound_message ||--o| agent_run : "triggers"
```

---

## 2. 完整表结构 DDL（一期 V1 初始化基线，共 10 张表）

> 注：一期不做真实后台鉴权（前端仅提供默认登录占位页），因此 V1 基线不包含 `admin_user` 表，待二期补齐权限体系时再通过新 Flyway 迁移脚本新增。

### 2.1 `llm_provider`（模型厂商配置表）

管理 DeepSeek、OpenAI、Anthropic 等模型厂商的连接信息。

```sql
CREATE TABLE llm_provider (
    id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    name              VARCHAR(64)     NOT NULL COMMENT '厂商展示名称, 如 DeepSeek / OpenAI',
    protocol          VARCHAR(32)     NOT NULL COMMENT '接口协议: OPENAI / ANTHROPIC',
    base_url          VARCHAR(512)    NOT NULL COMMENT 'API基础地址, 如 https://api.deepseek.com',
    api_key_encrypted TEXT            NOT NULL COMMENT 'AES-GCM加密后的API Key',
    api_key_masked    VARCHAR(64)     NOT NULL COMMENT '脱敏展示串, 如 sk-****1234',
    extra_headers_enc TEXT            NULL COMMENT '可选额外请求头JSON(加密存储)',
    timeout_seconds   INT             NOT NULL DEFAULT 120 COMMENT '单次模型请求读取超时(秒)',
    enabled           TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用: 1启用 0禁用',
    remark            VARCHAR(255)    NULL COMMENT '备注',
    created_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_llm_provider_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='大模型厂商配置表';
```

---

### 2.2 `llm_model`（具体模型表）

挂载在 `llm_provider` 下的具体模型（1 对多，如 DeepSeek 下的 `deepseek-chat`、`deepseek-reasoner`）。

```sql
CREATE TABLE llm_model (
    id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    provider_id        BIGINT UNSIGNED NOT NULL COMMENT '所属厂商ID(llm_provider.id)',
    model_code         VARCHAR(128)    NOT NULL COMMENT '调用API时传递的模型标识, 如 deepseek-chat',
    display_name       VARCHAR(128)    NOT NULL COMMENT '页面展示名称, 如 DeepSeek-V3',
    context_window     INT             NOT NULL DEFAULT 128000 COMMENT '上下文窗口大小(tokens)',
    max_output_tokens  INT             NULL COMMENT '默认最大输出Token数',
    support_tools      TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否支持Function/Tool Calling',
    support_reasoning  TINYINT(1)      NOT NULL DEFAULT 0 COMMENT '是否为推理模型(含思考过程输出)',
    enabled            TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用',
    created_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_llm_model_provider_code (provider_id, model_code),
    KEY idx_llm_model_provider (provider_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='具体模型配置表';
```

---

### 2.3 `mcp_server`（远程 MCP 服务配置表）

一期支持 `STREAMABLE_HTTP` 与 `SSE` 两种远程 MCP 接入。

```sql
CREATE TABLE mcp_server (
    id                    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    name                  VARCHAR(64)     NOT NULL COMMENT 'MCP服务名称(同时用于工具防重名前缀)',
    description           VARCHAR(255)    NULL COMMENT '功能说明',
    transport_type        VARCHAR(32)     NOT NULL COMMENT '传输类型: STREAMABLE_HTTP / SSE',
    endpoint_url          VARCHAR(512)    NOT NULL COMMENT 'MCP远程服务端点URL',
    auth_headers_encrypted TEXT           NULL COMMENT 'AES-GCM加密的认证请求头JSON(如Authorization)',
    timeout_seconds       INT             NOT NULL DEFAULT 30 COMMENT '单次工具调用超时(秒)',
    cached_tools_json     MEDIUMTEXT      NULL COMMENT '最近一次tools/list拉取的工具元数据JSON缓存',
    last_synced_at        DATETIME(3)     NULL COMMENT '工具列表最后同步时间',
    sync_status           VARCHAR(32)     NOT NULL DEFAULT 'PENDING' COMMENT '同步状态: PENDING / OK / FAILED',
    last_error            VARCHAR(512)    NULL COMMENT '最近一次同步失败错误信息',
    enabled               TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用',
    created_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_mcp_server_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='远程MCP服务配置表';
```

---

### 2.4 `agent`（Agent 定义表）

```sql
CREATE TABLE agent (
    id                    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    name                  VARCHAR(64)     NOT NULL COMMENT 'Agent名称',
    description           VARCHAR(255)    NULL COMMENT '职责说明',
    runtime_type          VARCHAR(32)     NOT NULL DEFAULT 'NATIVE' COMMENT '执行引擎类型: NATIVE(一期默认), 预留 CLAUDE_CODE_CLI / CODEX_CLI',
    runtime_config_json   TEXT            NULL COMMENT '可选: 扩展执行引擎专属配置JSON(如工作目录、工具白名单等)',
    model_id              BIGINT UNSIGNED NULL COMMENT '绑定的具体模型ID(llm_model.id, NATIVE模式必填)',
    system_prompt         TEXT            NOT NULL COMMENT '系统提示词',
    temperature           DECIMAL(3,2)    NULL COMMENT '采样温度, NULL表示使用模型默认值',
    max_tokens            INT             NULL COMMENT '单次响应最大输出Token, NULL表示跟随模型默认值',
    max_steps             INT             NOT NULL DEFAULT 10 COMMENT 'Agent Loop最大循环步数',
    run_timeout_seconds   INT             NOT NULL DEFAULT 180 COMMENT '单次任务总超时时间(秒)',
    tool_result_max_chars INT             NOT NULL DEFAULT 8000 COMMENT '单次工具返回值最大截断字符数',
    history_window_size   INT             NOT NULL DEFAULT 20 COMMENT '上下文保留最近消息条数',
    enabled               TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用',
    created_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_agent_name (name),
    KEY idx_agent_model (model_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='Agent配置表';
```

---

### 2.5 `agent_mcp_binding`（Agent 与 MCP 关联表）

```sql
CREATE TABLE agent_mcp_binding (
    id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    agent_id           BIGINT UNSIGNED NOT NULL COMMENT 'Agent ID(agent.id)',
    mcp_server_id      BIGINT UNSIGNED NOT NULL COMMENT 'MCP Server ID(mcp_server.id)',
    allowed_tools_json TEXT            NULL COMMENT '可选: 仅允许调用的工具名数组JSON, NULL表示允许该MCP下全部工具',
    created_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_agent_mcp (agent_id, mcp_server_id),
    KEY idx_binding_mcp (mcp_server_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='Agent与MCP绑定关系表';
```

---

### 2.6 `channel`（外部 IM 渠道配置表）

一期实现 `FEISHU`（飞书），通过 `type` + `config_encrypted` 保持对企微/钉钉/Slack 的平滑扩展。

```sql
CREATE TABLE channel (
    id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    name             VARCHAR(64)     NOT NULL COMMENT '渠道名称, 如 研发支持飞书机器人',
    type             VARCHAR(32)     NOT NULL COMMENT '渠道类型: FEISHU (后续扩展 WECOM/DINGTALK/SLACK)',
    agent_id         BIGINT UNSIGNED NULL COMMENT '固定绑定的Agent ID(agent.id, 允许先建渠道后绑定)',
    config_encrypted TEXT            NOT NULL COMMENT 'AES-GCM加密的渠道凭据配置JSON(如appId/appSecret)',
    config_summary   VARCHAR(255)    NULL COMMENT '脱敏摘要展示信息(如 appId=cli_xxx)',
    enabled          TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用并保持在线连接',
    runtime_status   VARCHAR(32)     NOT NULL DEFAULT 'STOPPED' COMMENT '运行状态: CONNECTED / CONNECTING / STOPPED / ERROR',
    last_error       VARCHAR(512)    NULL COMMENT '最近一次连接异常信息',
    created_at       DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at       DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_channel_name (name),
    KEY idx_channel_agent (agent_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='外部IM渠道配置表';
```

---

### 2.7 `channel_inbound_message`（渠道入站收件箱表 / Channel Inbox）

实现渠道层与 Agent 层的彻底解耦：所有外部 IM 触发消息先落此表做幂等与留存；当渠道尚未绑定 Agent 或绑定的 Agent 被临时禁用时，消息以 `PENDING_AGENT` 状态安全排队，待接入/恢复后补处理。

```sql
CREATE TABLE channel_inbound_message (
    id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    channel_id          BIGINT UNSIGNED NOT NULL COMMENT '来源渠道ID(channel.id)',
    external_message_id VARCHAR(128)    NOT NULL COMMENT '外部IM消息唯一ID(如飞书message_id)',
    session_key         VARCHAR(191)    NOT NULL COMMENT '推导出的会话键: {channelId}:DM:{uid} / {channelId}:GROUP:{gid}',
    chat_type           VARCHAR(16)     NOT NULL COMMENT '会话类型: DM / GROUP',
    external_chat_id    VARCHAR(128)    NOT NULL COMMENT '外部IM会话ID(飞书chat_id)',
    sender_id           VARCHAR(128)    NOT NULL COMMENT '发言人外部ID',
    sender_name         VARCHAR(64)     NULL COMMENT '发言人显示名',
    content             MEDIUMTEXT      NOT NULL COMMENT '清洗后的纯文本内容(群聊已剥离@机器人占位符)',
    raw_payload_json    MEDIUMTEXT      NULL COMMENT '脱敏后的原始事件关键信息JSON(便于排障)',
    status              VARCHAR(32)     NOT NULL COMMENT '状态: PENDING_AGENT / QUEUED / PROCESSING / COMPLETED / FAILED / EXPIRED / IGNORED',
    bound_agent_id      BIGINT UNSIGNED NULL COMMENT '实际分派处理的Agent ID',
    run_id              BIGINT UNSIGNED NULL COMMENT '关联触发的agent_run.id',
    status_reason       VARCHAR(255)    NULL COMMENT '状态原因(如未绑定Agent/超积压上限/超过24小时过期)',
    received_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '消息接收时间(用于24小时保鲜期判断)',
    processed_at        DATETIME(3)     NULL COMMENT '处理完成/终态时间',
    created_at          DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at          DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_inbound_channel_ext_id (channel_id, external_message_id),
    KEY idx_inbound_channel_status_recv (channel_id, status, received_at),
    KEY idx_inbound_session_status (session_key, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='渠道入站消息收件箱表';
```

---

### 2.8 `chat_session`（会话表）

统一承载飞书私聊、飞书群聊及 Web Playground 调试会话。

```sql
CREATE TABLE chat_session (
    id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    session_key       VARCHAR(191)    NOT NULL COMMENT '全局唯一会话键: {channelId}:DM:{uid} / {channelId}:GROUP:{gid} / PLAYGROUND:{agentId}:{uuid}',
    source_type       VARCHAR(32)     NOT NULL COMMENT '来源类型: CHANNEL / PLAYGROUND',
    channel_id        BIGINT UNSIGNED NULL COMMENT '渠道ID(Playground为NULL)',
    agent_id          BIGINT UNSIGNED NOT NULL COMMENT '当前关联Agent ID',
    chat_type         VARCHAR(16)     NOT NULL COMMENT '会话类型: DM / GROUP / PLAYGROUND',
    external_chat_id            VARCHAR(128)    NULL COMMENT '外部IM会话ID(飞书chat_id)',
    external_user_id            VARCHAR(128)    NULL COMMENT '外部私聊用户ID(群聊为NULL)',
    external_runtime_session_id VARCHAR(128)    NULL COMMENT '预留: 外部执行引擎(如CLI --resume)对应的会话ID',
    title                       VARCHAR(128)    NULL COMMENT '会话标题(群名/用户名/调试标题)',
    last_active_at    DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '最后活跃时间',
    created_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_chat_session_key (session_key),
    KEY idx_chat_session_agent_active (agent_id, last_active_at),
    KEY idx_chat_session_channel (channel_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='对话会话表';
```

---

### 2.9 `agent_run`（Agent 单次执行追踪表）

记录每一条用户触发消息对应的完整 Agent Loop 执行生命周期，支撑 Web 排障、耗时统计与 Token 观测。

```sql
CREATE TABLE agent_run (
    id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    session_id        BIGINT UNSIGNED NOT NULL COMMENT '所属会话ID(chat_session.id)',
    agent_id          BIGINT UNSIGNED NOT NULL COMMENT '执行的Agent ID',
    model_id          BIGINT UNSIGNED NULL COMMENT '实际使用的模型ID快照(NATIVE模式非空)',
    channel_id        BIGINT UNSIGNED NULL COMMENT '触发渠道ID(Playground为NULL)',
    trigger_msg_id    BIGINT UNSIGNED NULL COMMENT '触发本次执行的USER消息ID(chat_message.id)',
    status            VARCHAR(32)     NOT NULL COMMENT '状态: QUEUED / RUNNING / COMPLETED / MAX_STEPS_EXCEEDED / TIMEOUT / FAILED',
    steps_count       INT             NOT NULL DEFAULT 0 COMMENT '实际执行的Loop步数',
    tool_calls_count  INT             NOT NULL DEFAULT 0 COMMENT '实际工具调用总次数',
    prompt_tokens     INT             NOT NULL DEFAULT 0 COMMENT '累计输入Token',
    completion_tokens INT             NOT NULL DEFAULT 0 COMMENT '累计输出Token',
    error_message     TEXT            NULL COMMENT '失败原因(脱敏后)',
    started_at        DATETIME(3)     NULL COMMENT '开始执行时间',
    finished_at       DATETIME(3)     NULL COMMENT '执行结束时间',
    duration_ms       BIGINT          NULL COMMENT '执行耗时(毫秒)',
    created_at        DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_agent_run_session (session_id, id),
    KEY idx_agent_run_agent_status (agent_id, status, created_at),
    KEY idx_agent_run_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='Agent单次运行追踪表';
```

---

### 2.10 `chat_message`（会话消息历史表）

记录多轮上下文（`USER` / `ASSISTANT` / `TOOL`），仅在消息正式分配给具体 Agent 执行时写入，与渠道收件箱表彻底解耦。

```sql
CREATE TABLE chat_message (
    id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    session_id         BIGINT UNSIGNED NOT NULL COMMENT '所属会话ID(chat_session.id)',
    run_id             BIGINT UNSIGNED NULL COMMENT '所属执行ID(agent_run.id)',
    inbound_message_id BIGINT UNSIGNED NULL COMMENT '可选: 关联来源收件箱ID(channel_inbound_message.id, Playground为NULL)',
    role               VARCHAR(16)     NOT NULL COMMENT '角色: USER / ASSISTANT / TOOL',
    sender_id          VARCHAR(128)    NULL COMMENT '发言人外部ID(USER消息)',
    sender_name        VARCHAR(64)     NULL COMMENT '发言人姓名(群聊拼装上下文时带前缀)',
    content            MEDIUMTEXT      NULL COMMENT '消息正文(TOOL消息为截断后的结果文本)',
    reasoning_content  MEDIUMTEXT      NULL COMMENT '推理模型思考内容(如DeepSeek-R1 reasoning)',
    tool_calls_json    MEDIUMTEXT      NULL COMMENT 'ASSISTANT发起的工具调用列表JSON',
    tool_call_id       VARCHAR(128)    NULL COMMENT 'TOOL角色对应的tool_call_id',
    tool_name          VARCHAR(128)    NULL COMMENT 'TOOL角色对应的工具名',
    is_tool_error      TINYINT(1)      NOT NULL DEFAULT 0 COMMENT 'TOOL执行是否报错',
    created_at         DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_chat_message_session (session_id, id),
    KEY idx_chat_message_run (run_id),
    KEY idx_chat_message_inbound (inbound_message_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='会话消息历史表';
```

---

## 3. 关键设计说明

1. **Channel Inbox 与会话上下文解耦**：
   - 入站消息幂等去重由 `channel_inbound_message` 的联合唯一索引 `uk_inbound_channel_ext_id (channel_id, external_message_id)` 独立保障；无论渠道是否已绑定 Agent，同一条外部消息绝不会被重复受理或重复回复提示。
   - 未绑定 Agent 或 Agent 被禁用期间的消息只保存在 `channel_inbound_message`（状态为 `PENDING_AGENT`），不会提前创建脏的 `chat_session` / `chat_message`。
2. **上下文窗口加载时如何避免“孤立的 TOOL 消息”？**
   - 加载最近 `history_window_size` 条消息时，若窗口左边界恰好切在 `TOOL` 消息或带 `tool_calls` 却无对应 `TOOL` 结果的边界上，应用层必须向前/向后微调切片起点，确保喂给 OpenAI / Anthropic 的历史始终以合法的 `USER` 消息开头，且 `ASSISTANT(tool_calls)` 与后续 `TOOL` 消息成对完整，避免模型 API 返回 400 协议错误。
3. **凭据密钥管理**：
   - 表内所有 `_encrypted` 字段均通过统一 `CryptoService` 加密（AES-256-GCM，每条密文携带随机 12 字节 IV，格式如 `v1:{base64(iv + ciphertext + tag)}`），方便未来密钥轮换。
