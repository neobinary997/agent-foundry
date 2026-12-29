package com.agentfoundry.llm;

import java.util.Map;

record ResolvedEmbeddingModel(
        long modelId,
        long providerId,
        String baseUrl,
        String apiKey,
        Map<String, String> extraHeaders,
        String modelCode,
        int dimension,
        int maxInputTokens,
        int timeoutSeconds
) {
    ResolvedEmbeddingModel {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
    }

    @Override
    public String toString() {
        return "ResolvedEmbeddingModel[modelId=" + modelId + ", providerId=" + providerId + "]";
    }
}
