package com.agentfoundry.persistence.entity;

import com.agentfoundry.knowledge.document.ChunkingConfig;

import java.time.LocalDateTime;

public record KnowledgeBase(
        long id, String name, String description, long embeddingModelId, String embeddingModelName,
        Long pendingModelId, long activeVersion, int chunkSize, int chunkOverlap, boolean enabled,
        long documentCount, String status, String lastError, LocalDateTime updatedAt,
        String chunkStrategy, String chunkConfigJson, Integer embeddingMaxInputTokens
) {
    public ChunkingConfig chunkingConfig() {
        return new ChunkingSnapshot(chunkStrategy, chunkSize, chunkOverlap, chunkConfigJson).config();
    }
}
