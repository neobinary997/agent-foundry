package com.agentfoundry.session;

import java.time.LocalDateTime;

public record PlaygroundSessionSummary(
        Long id,
        String sessionKey,
        Long agentId,
        String title,
        LocalDateTime lastActiveAt,
        LocalDateTime createdAt
) {
}
