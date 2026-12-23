package com.agentfoundry.mcp;

public record ToolExecutionResult(
        boolean isError,
        String content,
        long durationMs,
        String displayName
) {
    public ToolExecutionResult {
        content = content == null ? "" : content;
    }
}
