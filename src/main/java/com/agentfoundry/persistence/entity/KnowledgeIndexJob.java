package com.agentfoundry.persistence.entity;

import com.agentfoundry.knowledge.document.ChunkingConfig;

public record KnowledgeIndexJob(
        long id, long knowledgeBaseId, Long documentId, Long modelId,
        Integer chunkSize, Integer chunkOverlap, String storageKey,
        String chunkStrategy, String chunkConfigJson, Integer maxInputTokens
) {
    public ChunkingConfig chunkingConfig() {
        return new ChunkingSnapshot(chunkStrategy, chunkSize, chunkOverlap, chunkConfigJson).config();
    }

    public boolean wholeBase() {
        return documentId == null;
    }
}
