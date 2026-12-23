package com.agentfoundry.playground;

import com.agentfoundry.persistence.entity.ChatSessionEntity;

import java.time.LocalDateTime;

public record PlaygroundSessionView(
        Long id,
        String sessionKey,
        Long agentId,
        String title,
        LocalDateTime lastActiveAt,
        LocalDateTime createdAt
) {
    public static PlaygroundSessionView from(ChatSessionEntity entity) {
        return new PlaygroundSessionView(
                entity.getId(),
                entity.getSessionKey(),
                entity.getAgentId(),
                entity.getTitle(),
                entity.getLastActiveAt(),
                entity.getCreatedAt()
        );
    }
}
