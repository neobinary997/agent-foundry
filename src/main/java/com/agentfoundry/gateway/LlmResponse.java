package com.agentfoundry.gateway;

import java.util.List;

public record LlmResponse(
        String text,
        String reasoningContent,
        List<ToolCall> toolCalls,
        String finishReason,
        TokenUsage tokenUsage
) {
    public LlmResponse {
        text = text == null ? "" : text;
        reasoningContent = reasoningContent == null ? "" : reasoningContent;
        toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
        tokenUsage = tokenUsage == null ? TokenUsage.ZERO : tokenUsage;
    }
}
