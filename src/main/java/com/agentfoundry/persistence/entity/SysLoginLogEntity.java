package com.agentfoundry.persistence.entity;

import java.time.LocalDateTime;

public record SysLoginLogEntity(Long id, Long userId, String username, String sourceIp,
                                String eventType, String result, String reasonCode, LocalDateTime createdAt) {
}
