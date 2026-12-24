package com.agentfoundry.knowledge.document;

import java.time.LocalDateTime;

public interface DocumentSource {
    record Input(String sourceId, String version, LocalDateTime updatedAt, String storageKey, String title) {}

    Document load(Input input);
}
