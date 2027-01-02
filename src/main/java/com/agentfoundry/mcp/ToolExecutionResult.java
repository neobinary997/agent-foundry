package com.agentfoundry.mcp;

public record ToolExecutionResult(
        boolean isError,
        String content,
        long durationMs,
        String displayName,
        Boolean truncated,
        boolean invoked
) {
    public ToolExecutionResult(boolean isError, String content, long durationMs, String displayName) {
        this(isError, content, durationMs, displayName, null, true);
    }

    public ToolExecutionResult {
        content = content == null ? "" : content;
    }
}
