package com.agentfoundry.admin.service;

import com.agentfoundry.auth.LoginEvent;
import com.agentfoundry.persistence.entity.SysLoginLogEntity;
import com.agentfoundry.persistence.mapper.SysLoginLogMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.time.ZoneOffset;

@Service
public class LoginLogWriter {
    private final SysLoginLogMapper logs;

    public LoginLogWriter(SysLoginLogMapper logs) {
        this.logs = logs;
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void write(LoginEvent event) {
        int count = logs.insert(new SysLoginLogEntity(null, event.userId(), event.username(), event.sourceIp(),
                event.eventType(), event.result(), event.reasonCode(),
                LocalDateTime.ofInstant(event.createdAt(), ZoneOffset.UTC)));
        if (count != 1) {
            throw new IllegalStateException("登录日志写入失败");
        }
    }
}
