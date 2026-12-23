package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.AgentRunEntity;

import java.time.LocalDateTime;

public record AgentRunView(
        Long id,
        Long sessionId,
        String sessionKey,
        String sourceType,
        Long agentId,
        String agentName,
        Long modelId,
        String modelCode,
        String modelDisplayName,
        Long channelId,
        Long triggerMsgId,
        String triggerPreview,
        String status,
        int stepsCount,
        int toolCallsCount,
        int promptTokens,
        int completionTokens,
        String errorMessage,
        LocalDateTime startedAt,
        LocalDateTime finishedAt,
        Long durationMs,
        LocalDateTime createdAt
) {
    public static AgentRunView from(AgentRunEntity e) {
        String preview = e.getTriggerContent();
        if (preview != null && preview.length() > 120) {
            preview = preview.substring(0, 120) + "...";
        }
        return new AgentRunView(
                e.getId(),
                e.getSessionId(),
                e.getSessionKey(),
                e.getSessionSourceType(),
                e.getAgentId(),
                e.getAgentName(),
                e.getModelId(),
                e.getModelCode(),
                e.getModelDisplayName(),
                e.getChannelId(),
                e.getTriggerMsgId(),
                preview,
                e.getStatus(),
                e.getStepsCount() != null ? e.getStepsCount() : 0,
                e.getToolCallsCount() != null ? e.getToolCallsCount() : 0,
                e.getPromptTokens() != null ? e.getPromptTokens() : 0,
                e.getCompletionTokens() != null ? e.getCompletionTokens() : 0,
                e.getErrorMessage(),
                e.getStartedAt(),
                e.getFinishedAt(),
                e.getDurationMs(),
                e.getCreatedAt()
        );
    }
}
