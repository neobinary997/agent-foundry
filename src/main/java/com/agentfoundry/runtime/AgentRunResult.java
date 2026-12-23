package com.agentfoundry.runtime;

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
