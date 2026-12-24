package com.agentfoundry.persistence.entity;

import com.agentfoundry.knowledge.document.ChunkingConfig;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.json.JsonMapper;

import java.util.Map;

/** Keep strategy-specific JSON at the storage boundary. */
public record ChunkingSnapshot(String strategy, int size, int overlap, String optionsJson) {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final TypeReference<Map<String, Object>> OPTIONS = new TypeReference<>() {};

    public static ChunkingSnapshot from(ChunkingConfig config) {
        return new ChunkingSnapshot(config.strategy(), config.chunkSize(), config.chunkOverlap(),
                JSON.writeValueAsString(config.options()));
    }

    public ChunkingConfig config() {
        return new ChunkingConfig(strategy, size, overlap, JSON.readValue(optionsJson, OPTIONS));
    }
}
