CREATE TABLE sys_user (
    id                    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    username              VARCHAR(64)     NOT NULL COMMENT '登录账号',
    display_name          VARCHAR(64)     NOT NULL COMMENT '展示名称',
    password_hash         VARCHAR(100)    NOT NULL COMMENT 'BCrypt密码哈希',
    role                  VARCHAR(32)     NOT NULL COMMENT '角色: SUPER_ADMIN / ADMIN',
    enabled               TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否启用',
    must_change_password  TINYINT(1)      NOT NULL DEFAULT 1 COMMENT '是否必须修改密码',
    failed_login_count    INT             NOT NULL DEFAULT 0 COMMENT '连续登录失败次数',
    locked_until          DATETIME(3)     NULL COMMENT '锁定截止时间',
    last_login_at         DATETIME(3)     NULL COMMENT '最近登录时间',
    created_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at            DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_sys_user_username (username),
    KEY idx_sys_user_role_enabled (role, enabled)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统用户表';

CREATE TABLE sys_login_log (
    id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
    user_id      BIGINT UNSIGNED NULL COMMENT '用户ID，未知账号为NULL',
    username     VARCHAR(64)     NOT NULL COMMENT '登录账号',
    source_ip    VARCHAR(45)     NOT NULL COMMENT '来源IP地址',
    event_type   VARCHAR(32)     NOT NULL COMMENT '事件类型: LOGIN / LOGOUT',
    result       VARCHAR(32)     NOT NULL COMMENT '结果: SUCCESS / FAILURE / LOCKED',
    reason_code  VARCHAR(64)     NULL COMMENT '原因代码',
    created_at   DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_sys_login_log_user_time (user_id, created_at DESC, id DESC),
    KEY idx_sys_login_log_username_time (username, created_at DESC, id DESC),
    KEY idx_sys_login_log_result_time (result, created_at DESC, id DESC),
    KEY idx_sys_login_log_time (created_at DESC, id DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='登录退出日志表';

ALTER TABLE chat_session
    ADD COLUMN owner_user_id BIGINT UNSIGNED NULL COMMENT 'Playground所属用户ID',
    ADD KEY idx_chat_session_owner_agent_active (owner_user_id, agent_id, last_active_at, id);

ALTER TABLE agent_run
    ADD COLUMN owner_user_id BIGINT UNSIGNED NULL COMMENT 'Playground所属用户ID',
    ADD KEY idx_agent_run_owner (owner_user_id, id);
