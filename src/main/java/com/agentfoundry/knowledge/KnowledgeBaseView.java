package com.agentfoundry.knowledge;

import com.agentfoundry.llm.ModelSummary;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

public record KnowledgeBaseView(
        long id, String name, String description, long embeddingModelId, String embeddingModelName,
        Long pendingModelId, int chunkSize, int chunkOverlap, boolean enabled, long documentCount,
        List<String> agentNames, String status, String lastError, LocalDateTime updatedAt,
        String chunkStrategy, Map<String, Object> chunkConfig, Integer embeddingMaxInputTokens
) {
    public static KnowledgeBaseView from(KnowledgeBase base, ModelSummary model, List<String> agentNames) {
        return new KnowledgeBaseView(
                base.id(),
                base.name(),
                base.description(),
                base.embeddingModelId(),
                model != null ? model.displayName() : null,
                base.pendingModelId(),
                base.chunkSize(),
                base.chunkOverlap(),
                base.enabled(),
                base.documentCount(),
                agentNames,
                base.status(),
                base.lastError(),
                base.updatedAt(),
                base.chunkStrategy(),
                base.chunkingConfig().options(),
                model != null ? model.maxInputTokens() : null
        );
    }
}
