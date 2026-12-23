package com.agentfoundry.auth;

import java.time.Instant;

public record LoginEvent(Long userId, String username, String sourceIp, String eventType,
                         String result, String reasonCode, Instant createdAt) {
}
