package com.agentfoundry.admin.service;

import com.agentfoundry.auth.LoginEvent;
import com.agentfoundry.common.api.RequestIdHolder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

@Component
public class LoginLogListener {
    private static final Logger log = LoggerFactory.getLogger(LoginLogListener.class);
    private final LoginLogWriter writer;

    public LoginLogListener(LoginLogWriter writer) {
        this.writer = writer;
    }

    @EventListener
    public void onLoginEvent(LoginEvent event) {
        try {
            writer.write(event);
        } catch (RuntimeException ex) {
            // 数据库异常可能包含 SQL 或绑定值，告警仅保留请求 ID。
            log.warn("登录日志写入失败 requestId={}", RequestIdHolder.current());
        }
    }
}
