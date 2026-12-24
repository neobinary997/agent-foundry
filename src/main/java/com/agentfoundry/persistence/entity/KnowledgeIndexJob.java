package com.agentfoundry.persistence.entity;

public record KnowledgeIndexJob(
        long id, long knowledgeBaseId, Long documentId, Long modelId,
        Integer chunkSize, Integer chunkOverlap, String storageKey
) {
    public boolean wholeBase() {
        return documentId == null;
    }
}
