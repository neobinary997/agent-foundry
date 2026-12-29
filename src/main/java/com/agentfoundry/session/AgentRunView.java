package com.agentfoundry.session;

import com.agentfoundry.agent.AgentSummary;
import com.agentfoundry.llm.ModelSummary;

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
    public static AgentRunView from(AgentRunEntity e, AgentSummary agent, ModelSummary model) {
        String preview = e.getTriggerContent();
        if (preview != null && preview.codePointCount(0, preview.length()) > 120) {
            preview = preview.substring(0, preview.offsetByCodePoints(0, 120)) + "...";
        }
        return new AgentRunView(
                e.getId(),
                e.getSessionId(),
                e.getSessionKey(),
                e.getSessionSourceType(),
                e.getAgentId(),
                agent != null ? agent.name() : null,
                e.getModelId(),
                model != null ? model.modelCode() : null,
                model != null ? model.displayName() : null,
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
