package com.agentfoundry.runtime;

import com.agentfoundry.gateway.LlmProtocol;

import java.util.Map;

public record ModelEndpoint(
        LlmProtocol protocol,
        String baseUrl,
        String apiKey,
        Map<String, String> extraHeaders,
        String modelCode,
        Integer maxOutputTokens,
        int timeoutSeconds,
        boolean supportTools
) {
    public ModelEndpoint {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
    }
}
