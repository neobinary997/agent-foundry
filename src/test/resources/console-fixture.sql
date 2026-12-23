-- 只包含控制台集成测试涉及的列。各测试使用独立账号和会话。
CREATE TABLE sys_user (
    id BIGINT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(64) UNIQUE, display_name VARCHAR(64),
    password_hash VARCHAR(100), role VARCHAR(32), enabled BOOLEAN, must_change_password BOOLEAN,
    failed_login_count INT DEFAULT 0, locked_until TIMESTAMP(3), last_login_at TIMESTAMP(3)
);
CREATE TABLE sys_login_log (
    id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id BIGINT, username VARCHAR(64), source_ip VARCHAR(45),
    event_type VARCHAR(32), result VARCHAR(32), reason_code VARCHAR(64), created_at TIMESTAMP(3)
);
CREATE TABLE agent (id BIGINT PRIMARY KEY, name VARCHAR(64));
CREATE TABLE llm_model (id BIGINT PRIMARY KEY, model_code VARCHAR(64), display_name VARCHAR(64));
CREATE TABLE channel (id BIGINT PRIMARY KEY);
CREATE TABLE chat_session (
    id BIGINT AUTO_INCREMENT PRIMARY KEY, session_key VARCHAR(191) UNIQUE, source_type VARCHAR(32),
    channel_id BIGINT, owner_user_id BIGINT, agent_id BIGINT, chat_type VARCHAR(16),
    external_chat_id VARCHAR(128), external_user_id VARCHAR(128), external_runtime_session_id VARCHAR(128),
    title VARCHAR(128), last_active_at TIMESTAMP, created_at TIMESTAMP, updated_at TIMESTAMP
);
CREATE TABLE agent_run (
    id BIGINT AUTO_INCREMENT PRIMARY KEY, session_id BIGINT, agent_id BIGINT, model_id BIGINT,
    channel_id BIGINT, owner_user_id BIGINT, trigger_msg_id BIGINT, status VARCHAR(32),
    steps_count INT, tool_calls_count INT, prompt_tokens INT, completion_tokens INT, error_message TEXT,
    started_at TIMESTAMP, finished_at TIMESTAMP, duration_ms BIGINT, created_at TIMESTAMP
);
CREATE TABLE chat_message (
    id BIGINT AUTO_INCREMENT PRIMARY KEY, session_id BIGINT, run_id BIGINT, inbound_message_id BIGINT,
    role VARCHAR(16), sender_id VARCHAR(128), sender_name VARCHAR(64), content TEXT, reasoning_content TEXT,
    tool_calls_json TEXT, tool_call_id VARCHAR(128), tool_name VARCHAR(128), is_tool_error BOOLEAN, created_at TIMESTAMP
);
INSERT INTO channel VALUES (6);
INSERT INTO chat_session (id, session_key, source_type, channel_id, owner_user_id, agent_id) VALUES
    (1, 'PLAYGROUND:3:mine', 'PLAYGROUND', NULL, 7, 3),
    (2, 'PLAYGROUND:3:other', 'PLAYGROUND', NULL, 8, 3),
    (3, 'PLAYGROUND:3:legacy', 'PLAYGROUND', NULL, NULL, 3),
    (4, '6:3:DM:sample', 'CHANNEL', 6, NULL, 3),
    (5, 'PLAYGROUND:3:conflict', 'PLAYGROUND', 6, 7, 3),
    (6, 'PLAYGROUND:4:removable', 'PLAYGROUND', NULL, 7, 4);
INSERT INTO agent_run (id, session_id, agent_id, channel_id, owner_user_id, trigger_msg_id) VALUES
    (10, 1, 3, NULL, 7, 100), (11, 2, 3, NULL, 8, 101), (12, 3, 3, NULL, NULL, 102),
    (13, 4, 3, 6, NULL, NULL), (14, 1, 3, NULL, 8, 103), (15, 2, 4, NULL, 8, NULL),
    (16, 5, 3, NULL, 7, NULL), (17, 99, 3, 6, NULL, NULL), (18, 1, 3, NULL, 7, 101),
    (19, 6, 4, NULL, 7, 105);
INSERT INTO chat_message (id, session_id, run_id, role, content) VALUES
    (100, 1, 10, 'USER', 'mine'), (101, 2, 11, 'USER', 'other'), (102, 3, 12, 'USER', 'legacy'),
    (103, 1, 14, 'USER', 'conflict'), (104, 2, 10, 'USER', 'mismatch'), (105, 6, 19, 'USER', 'removable');
