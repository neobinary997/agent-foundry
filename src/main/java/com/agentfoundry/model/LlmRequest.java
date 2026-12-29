package com.agentfoundry.model;

import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.ToolChoice;
import com.agentfoundry.runtime.api.ToolDefinition;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

public record LlmRequest(
        String baseUrl,
        String apiKey,
        Map<String, String> extraHeaders,
        String modelCode,
        String systemPrompt,
        List<LlmMessage> messages,
        List<ToolDefinition> tools,
        BigDecimal temperature,
        Integer maxTokens,
        int timeoutSeconds,
        ToolChoice toolChoice,
        boolean lowReasoningEffort
) {
    public LlmRequest(
            String baseUrl,
            String apiKey,
            Map<String, String> extraHeaders,
            String modelCode,
            String systemPrompt,
            List<LlmMessage> messages,
            List<ToolDefinition> tools,
            BigDecimal temperature,
            Integer maxTokens,
            int timeoutSeconds
    ) {
        this(baseUrl, apiKey, extraHeaders, modelCode, systemPrompt, messages, tools, temperature, maxTokens, timeoutSeconds, ToolChoice.AUTO, false);
    }

    public LlmRequest {
        extraHeaders = extraHeaders == null ? Map.of() : Map.copyOf(extraHeaders);
        messages = messages == null ? List.of() : List.copyOf(messages);
        tools = tools == null ? List.of() : List.copyOf(tools);
        if (timeoutSeconds <= 0) {
            timeoutSeconds = 120;
        }
        if (toolChoice == null) {
            toolChoice = ToolChoice.AUTO;
        }
    }

    @Override
    public String toString() {
        return "LlmRequest{"
                + "baseUrl='" + baseUrl + '\''
                + ", apiKey='[REDACTED]'"
                + ", extraHeaders=" + (extraHeaders.isEmpty() ? "{}" : "[REDACTED:" + extraHeaders.size() + "]")
                + ", modelCode='" + modelCode + '\''
                + ", messagesCount=" + messages.size()
                + ", toolsCount=" + tools.size()
                + ", toolChoice=" + toolChoice
                + ", temperature=" + temperature
                + ", maxTokens=" + maxTokens
                + ", timeoutSeconds=" + timeoutSeconds
                + '}';
    }
}
