package com.agentfoundry.knowledge.document;

import java.util.function.Consumer;

/** Strategies emit in source order. The caller enforces global document limits while collecting. */
@FunctionalInterface
public interface ChunkingStrategy {
    void split(Document document, ChunkingConfig config, int effectiveSize, Consumer<DocumentChunk> output);
}
