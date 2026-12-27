package com.agentfoundry.runtime;

import com.agentfoundry.gateway.LlmProtocol;

import java.util.Map;

public record ModelEndpoint(
        LlmProtocol protocol,
        String baseUrl,
        String apiKey,
        Map<String, String> extraHeaders,
        String modelCode,
        Integer contextWindow,
        Integer maxOutputTokens,
        int timeoutSeconds,
        boolean supportTools
) {
    public static final int DEFAULT_CONTEXT_WINDOW = 65_536;

    public ModelEndpoint(
            LlmProtocol protocol,
            String baseUrl,
            String apiKey,
            Map<String, String> extraHeaders,
            String modelCode,
            Integer maxOutputTokens,
            int timeoutSeconds,
            boolean supportTools
    ) {
        this(protocol, baseUrl, apiKey, extraHeaders, modelCode, null, maxOutputTokens, timeoutSeconds, supportTools);
    }

    public ModelEndpoint {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
    }

    public int effectiveContextWindow() {
        return contextWindow != null && contextWindow > 0 ? contextWindow : DEFAULT_CONTEXT_WINDOW;
    }
}
