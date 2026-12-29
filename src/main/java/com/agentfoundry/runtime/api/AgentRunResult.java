package com.agentfoundry.runtime.api;

public record AgentRunResult(
        long runId,
        AgentRunStatus status,
        String finalText,
        int stepsCount,
        int toolCallsCount,
        int promptTokens,
        int completionTokens,
        String errorMessage,
        long durationMs
) {
}
