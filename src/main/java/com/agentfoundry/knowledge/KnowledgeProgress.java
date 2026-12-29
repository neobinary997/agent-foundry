package com.agentfoundry.knowledge;

import java.time.LocalDateTime;
import java.util.List;

public record KnowledgeProgress(State state, List<Task> tasks) {
    public record State(LocalDateTime updatedAt, Long pendingModelId, boolean busy) {}
    public record Task(long id, Long documentId, String status, int progress, String lastError) {}
}
