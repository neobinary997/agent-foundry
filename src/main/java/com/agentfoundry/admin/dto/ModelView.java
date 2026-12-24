package com.agentfoundry.admin.dto;

import com.agentfoundry.persistence.entity.LlmModelEntity;

import java.time.LocalDateTime;

public record ModelView(
        Long id,
        Long providerId,
        String providerName,
        String providerProtocol,
        boolean providerEnabled,
        String modelCode,
        String modelType,
        Integer embeddingDimension,
        Integer maxInputTokens,
        String displayName,
        int contextWindow,
        Integer maxOutputTokens,
        boolean supportTools,
        boolean supportReasoning,
        boolean enabled,
        LocalDateTime createdAt,
        LocalDateTime updatedAt
) {
    public static ModelView from(LlmModelEntity entity) {
        return new ModelView(
                entity.getId(),
                entity.getProviderId(),
                entity.getProviderName(),
                entity.getProviderProtocol(),
                Boolean.TRUE.equals(entity.getProviderEnabled()),
                entity.getModelCode(),
                entity.getModelType(),
                entity.getEmbeddingDimension(),
                entity.getMaxInputTokens(),
                entity.getDisplayName(),
                entity.getContextWindow() != null ? entity.getContextWindow() : 128000,
                entity.getMaxOutputTokens(),
                Boolean.TRUE.equals(entity.getSupportTools()),
                Boolean.TRUE.equals(entity.getSupportReasoning()),
                Boolean.TRUE.equals(entity.getEnabled()),
                entity.getCreatedAt(),
                entity.getUpdatedAt()
        );
    }
}
