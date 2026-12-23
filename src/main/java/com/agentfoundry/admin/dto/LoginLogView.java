package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.SysLoginLogEntity;

import java.time.Instant;
import java.time.ZoneOffset;

public record LoginLogView(Long id, Long userId, String username, String sourceIp, String eventType,
                           String result, String reasonCode, Instant createdAt) {
    public static LoginLogView from(SysLoginLogEntity entity) {
        return new LoginLogView(entity.id(), entity.userId(), entity.username(), entity.sourceIp(),
                entity.eventType(), entity.result(), entity.reasonCode(), entity.createdAt().toInstant(ZoneOffset.UTC));
    }
}
