package com.agentfoundry.llm;

import com.agentfoundry.model.LlmProtocol;

import java.util.Map;

record ResolvedChatModel(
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
    ResolvedChatModel {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
    }

    @Override
    public String toString() {
        return "ResolvedChatModel[modelId=" + modelId + ", providerId=" + providerId + "]";
    }
}
