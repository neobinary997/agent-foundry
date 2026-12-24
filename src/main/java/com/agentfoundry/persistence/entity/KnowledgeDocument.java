package com.agentfoundry.persistence.entity;

import java.time.LocalDateTime;

public record KnowledgeDocument(
        long id, String name, long sizeBytes, String status, int progress,
        String lastError, long chunkCount, LocalDateTime updatedAt
) {}
