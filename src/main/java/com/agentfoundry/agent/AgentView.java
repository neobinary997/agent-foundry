package com.agentfoundry.agent;

import com.agentfoundry.llm.ModelSummary;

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
        List<Long> skillIds,
        List<Long> knowledgeBaseIds,
        String knowledgeMode,
        int knowledgeTopK,
        double knowledgeMinScore,
        int knowledgeMaxChars,
        LocalDateTime createdAt,
        LocalDateTime updatedAt
) {
    static boolean isAvailable(ModelSummary model) {
        return model != null && model.enabled() && model.isChat() && model.providerEnabled();
    }

    public static AgentView from(AgentEntity entity, ModelSummary model, List<AgentMcpBindingView> mcpBindings) {
        boolean available = entity.getModelId() != null && isAvailable(model);
        return new AgentView(
                entity.getId(),
                entity.getName(),
                entity.getDescription(),
                entity.getRuntimeType(),
                entity.getRuntimeConfigJson(),
                entity.getModelId(),
                model != null ? model.modelCode() : null,
                model != null ? model.displayName() : null,
                model != null ? model.providerId() : null,
                model != null ? model.providerName() : null,
                model != null ? model.providerProtocol() : null,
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
                List.of(entity.getSkillIds()),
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
