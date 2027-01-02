package com.agentfoundry.runtime.api;

import java.util.Objects;

/** The model, the stored conversation and event subscribers can receive different representations. */
public record ToolResult(boolean isError, String content, long durationMs, String historyContent, String preview,
                         Boolean truncated, Boolean invoked) {
    public ToolResult(boolean isError, String content, long durationMs, String historyContent, String preview,
                      Boolean truncated) {
        this(isError, content, durationMs, historyContent, preview, truncated, true);
    }

    public ToolResult(boolean isError, String content, long durationMs, String historyContent, String preview) {
        this(isError, content, durationMs, historyContent, preview, null);
    }

    public ToolResult withInvocation(Boolean attempted) {
        return new ToolResult(isError, content, durationMs, historyContent, preview, truncated, attempted);
    }

    public ToolResult {
        content = Objects.requireNonNullElse(content, "");
        historyContent = Objects.requireNonNullElse(historyContent, "");
        preview = Objects.requireNonNullElse(preview, "");
    }

    /** Sensitive tools using this shorthand only share content with the model. */
    public ToolResult(boolean isError, String content, long durationMs) {
        this(isError, content, durationMs, content, content);
    }
}
