package com.agentfoundry.llm;

import java.util.Map;

public record ResolvedEmbeddingModel(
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
    public ResolvedEmbeddingModel {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
    }
}
