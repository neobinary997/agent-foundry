package com.agentfoundry.playground;

import com.agentfoundry.session.PlaygroundSessionSummary;

import java.time.LocalDateTime;

public record PlaygroundSessionView(
        Long id,
        String sessionKey,
        Long agentId,
        String title,
        LocalDateTime lastActiveAt,
        LocalDateTime createdAt
) {
    public static PlaygroundSessionView from(PlaygroundSessionSummary summary) {
        return new PlaygroundSessionView(
                summary.id(),
                summary.sessionKey(),
                summary.agentId(),
                summary.title(),
                summary.lastActiveAt(),
                summary.createdAt()
        );
    }
}
