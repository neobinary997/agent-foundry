package com.agentfoundry.runtime.api;

import java.util.List;

public record LlmResponse(
        String text,
        String reasoningContent,
        List<ToolCall> toolCalls,
        String finishReason,
        TokenUsage tokenUsage,
        boolean streamCompleted
) {
    public LlmResponse(
            String text,
            String reasoningContent,
            List<ToolCall> toolCalls,
            String finishReason,
            TokenUsage tokenUsage
    ) {
        this(text, reasoningContent, toolCalls, finishReason, tokenUsage, true);
    }

    public LlmResponse {
        text = text == null ? "" : text;
        reasoningContent = reasoningContent == null ? "" : reasoningContent;
        toolCalls = toolCalls == null ? List.of() : List.copyOf(toolCalls);
        tokenUsage = tokenUsage == null ? TokenUsage.ZERO : tokenUsage;
    }

    public boolean isTruncatedByLength() {
        return "length".equalsIgnoreCase(finishReason)
                || "max_tokens".equalsIgnoreCase(finishReason);
    }

    public boolean isIncompleteStream() {
        return !streamCompleted;
    }
}
