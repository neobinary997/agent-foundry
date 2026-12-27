package com.agentfoundry.llm;

public interface ModelUsageGuard {

    default void ensureCanDelete(long modelId) {
    }

    default void ensureCanChangeType(long modelId) {
    }

    default void ensureCanMutateEmbedding(long modelId, boolean providerChanged) {
    }
}
