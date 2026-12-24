package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.AgentEntity;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

public record AgentView(
        Long id,
        String name,
        String description,
        String runtimeType,
        String runtimeConfigJson,
        Long modelId,
        String modelCode,
        String modelDisplayName,
        Long providerId,
        String providerName,
        String providerProtocol,
        boolean modelAvailable,
        String systemPrompt,
        BigDecimal temperature,
        Integer maxTokens,
        int maxSteps,
        int runTimeoutSeconds,
        int toolResultMaxChars,
        int historyWindowSize,
        boolean enabled,
        List<AgentMcpBindingView> mcpBindings,
        List<Long> knowledgeBaseIds,
        String knowledgeMode,
        int knowledgeTopK,
        double knowledgeMinScore,
        int knowledgeMaxChars,
        LocalDateTime createdAt,
        LocalDateTime updatedAt
) {
    public static AgentView from(AgentEntity entity) {
        return from(entity, List.of());
    }

    public static AgentView from(AgentEntity entity, List<AgentMcpBindingView> mcpBindings) {
        boolean available = entity.getModelId() != null
                && Boolean.TRUE.equals(entity.getModelEnabled())
                && Boolean.TRUE.equals(entity.getProviderEnabled());
        return new AgentView(
                entity.getId(),
                entity.getName(),
                entity.getDescription(),
                entity.getRuntimeType(),
                entity.getRuntimeConfigJson(),
                entity.getModelId(),
                entity.getModelCode(),
                entity.getModelDisplayName(),
                entity.getProviderId(),
                entity.getProviderName(),
                entity.getProviderProtocol(),
                available,
                entity.getSystemPrompt(),
                entity.getTemperature(),
                entity.getMaxTokens(),
                entity.getMaxSteps() != null ? entity.getMaxSteps() : 10,
                entity.getRunTimeoutSeconds() != null ? entity.getRunTimeoutSeconds() : 180,
                entity.getToolResultMaxChars() != null ? entity.getToolResultMaxChars() : 8000,
                entity.getHistoryWindowSize() != null ? entity.getHistoryWindowSize() : 20,
                Boolean.TRUE.equals(entity.getEnabled()),
                mcpBindings == null ? List.of() : List.copyOf(mcpBindings),
                List.of(entity.getKnowledgeBaseIds()),
                entity.getKnowledgeMode(),
                entity.getKnowledgeTopK(),
                entity.getKnowledgeMinScore(),
                entity.getKnowledgeMaxChars(),
                entity.getCreatedAt(),
                entity.getUpdatedAt()
        );
    }
}
