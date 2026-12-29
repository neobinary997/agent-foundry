package com.agentfoundry.knowledge;

import java.time.LocalDateTime;

public record KnowledgeDocument(
        long id, String name, long sizeBytes, String status, int progress,
        String lastError, long chunkCount, LocalDateTime updatedAt, long jobId
) {}
