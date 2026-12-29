package com.agentfoundry.llm;

import com.agentfoundry.gateway.LlmProtocol;

import java.util.Map;

public record ResolvedChatModel(
        long modelId,
        long providerId,
        LlmProtocol protocol,
        String baseUrl,
        String apiKey,
        Map<String, String> extraHeaders,
        String modelCode,
        Integer contextWindow,
        Integer maxOutputTokens,
        int timeoutSeconds,
        boolean supportTools,
        boolean supportReasoning
) {
    public ResolvedChatModel {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
    }
}
