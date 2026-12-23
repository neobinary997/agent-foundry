-- AgentFoundry-Java V1 Initial Schema (10 tables)
-- Aligned strictly with docs/database-schema.md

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

CREATE TABLE mcp_server (
    id                     BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    name                   VARCHAR(64)     NOT NULL COMMENT 'MCP服务名称(同时用于工具防重名前缀)',
    description            VARCHAR(255)    NULL COMMENT '功能说明',
    transport_type         VARCHAR(32)     NOT NULL COMMENT '传输类型: STREAMABLE_HTTP / SSE',
    endpoint_url           VARCHAR(512)    NOT NULL COMMENT 'MCP远程服务端点URL',
    auth_headers_encrypted TEXT            NULL COMMENT 'AES-GCM加密的认证请求头JSON(如Authorization)',
    timeout_seconds        INT             NOT NULL DEFAULT 30 COMMENT '单次工具调用超时(秒)',
    cached_tools_json      MEDIUMTEXT      NULL COMMENT '最近一次tools/list拉取的工具元数据JSON缓存',
    last_synced_at         DATETIME(3)     NULL COMMENT '工具列表最后同步时间',
    sync_status            VARCHAR(32)     NOT NULL DEFAULT 'PENDING' COMMENT '同步状态: PENDING / OK / FAILED',
    last_error             VARCHAR(512)    NULL COMMENT '最近一次同步失败错误信息',
    enabled                TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用',
    created_at             DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at             DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_mcp_server_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='远程MCP服务配置表';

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

CREATE TABLE chat_session (
    id                          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    session_key                 VARCHAR(191)    NOT NULL COMMENT '全局唯一会话键: {channelId}:DM:{uid} / {channelId}:GROUP:{gid} / PLAYGROUND:{agentId}:{uuid}',
    source_type                 VARCHAR(32)     NOT NULL COMMENT '来源类型: CHANNEL / PLAYGROUND',
    channel_id                  BIGINT UNSIGNED NULL COMMENT '渠道ID(Playground为NULL)',
    agent_id                    BIGINT UNSIGNED NOT NULL COMMENT '当前关联Agent ID',
    chat_type                   VARCHAR(16)     NOT NULL COMMENT '会话类型: DM / GROUP / PLAYGROUND',
    external_chat_id            VARCHAR(128)    NULL COMMENT '外部IM会话ID(飞书chat_id)',
    external_user_id            VARCHAR(128)    NULL COMMENT '外部私聊用户ID(群聊为NULL)',
    external_runtime_session_id VARCHAR(128)    NULL COMMENT '预留: 外部执行引擎(如CLI --resume)对应的会话ID',
    title                       VARCHAR(128)    NULL COMMENT '会话标题(群名/用户名/调试标题)',
    last_active_at              DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) COMMENT '最后活跃时间',
    created_at                  DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at                  DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_chat_session_key (session_key),
    KEY idx_chat_session_agent_active (agent_id, last_active_at),
    KEY idx_chat_session_channel (channel_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='对话会话表';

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
