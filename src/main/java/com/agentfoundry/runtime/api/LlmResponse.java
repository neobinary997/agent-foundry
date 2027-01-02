package com.agentfoundry.runtime.api;

import java.util.List;

public record LlmResponse(
        String text,
        String reasoningContent,
        List<ToolCall> toolCalls,
        String finishReason,
        TokenUsage tokenUsage,
        boolean streamCompleted,
        ReportedUsage reportedUsage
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

    /** Provider counters before normalization. Null means absent, including on synthetic responses. */
    public record ReportedUsage(Integer input, Integer output, Integer cacheRead, Integer cacheWrite) {}

    public LlmResponse(String text, String reasoningContent, List<ToolCall> calls, String finishReason,
                       TokenUsage usage, boolean streamCompleted) {
        this(text, reasoningContent, calls, finishReason, usage, streamCompleted, usage == null ? null :
                new ReportedUsage(usage.promptTokens(), usage.completionTokens(),
                        usage.cachedPromptTokens() > 0 ? usage.cachedPromptTokens() : null, null));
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
