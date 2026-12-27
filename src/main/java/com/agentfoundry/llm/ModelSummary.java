package com.agentfoundry.llm;

public record ModelSummary(
        long id,
        long providerId,
        String providerName,
        String providerProtocol,
        boolean providerEnabled,
        String modelCode,
        String displayName,
        String modelType,
        Integer contextWindow,
        Integer maxOutputTokens,
        Integer embeddingDimension,
        Integer maxInputTokens,
        boolean supportTools,
        boolean supportReasoning,
        boolean enabled
) {
    public boolean isChat() {
        return "CHAT".equals(modelType);
    }

    public boolean isEmbedding() {
        return "EMBEDDING".equals(modelType);
    }
}
