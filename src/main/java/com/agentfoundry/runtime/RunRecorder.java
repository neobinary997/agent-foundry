package com.agentfoundry.runtime;

import java.time.LocalDateTime;

public interface RunRecorder {

    RunRecorder NOOP = new RunRecorder() {};

    default void recordAssistantMessage(
            long sessionId,
            long runId,
            String content,
            String reasoningContent,
            String toolCallsJson
    ) {
    }

    default void recordToolMessage(
            long sessionId,
            long runId,
            String toolCallId,
            String toolName,
            String content,
            boolean isError
    ) {
    }

    default void recordKnowledgeTrace(long runId, String traceJson) {
    }

    default void recordRunFinished(
            long runId,
            AgentRunStatus status,
            int stepsCount,
            int toolCallsCount,
            int promptTokens,
            int completionTokens,
            String errorMessage,
            LocalDateTime finishedAt,
            long durationMs
    ) {
    }
}
