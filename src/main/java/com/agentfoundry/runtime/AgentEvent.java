package com.agentfoundry.runtime;

public sealed interface AgentEvent {

    String eventType();

    record RunStarted(long runId, long sessionId) implements AgentEvent {
        @Override
        public String eventType() {
            return "run_started";
        }
    }

    record StepStarted(int step) implements AgentEvent {
        @Override
        public String eventType() {
            return "step_started";
        }
    }

    record StepFinished(
            int step,
            String finishReason,
            int promptTokens,
            int completionTokens,
            long durationMs,
            int toolCallsCount,
            boolean contextCompacted
    ) implements AgentEvent {
        @Override
        public String eventType() {
            return "step_finished";
        }
    }

    record ReasoningDelta(String delta) implements AgentEvent {
        @Override
        public String eventType() {
            return "reasoning_delta";
        }
    }

    record TextDelta(String delta) implements AgentEvent {
        @Override
        public String eventType() {
            return "text_delta";
        }
    }

    record ToolCallStarted(String toolCallId, String toolName, String displayName, String argumentsJson) implements AgentEvent {
        @Override
        public String eventType() {
            return "tool_call_started";
        }
    }

    record ToolCallFinished(
            String toolCallId,
            String displayName,
            boolean isError,
            long durationMs,
            String preview
    ) implements AgentEvent {
        @Override
        public String eventType() {
            return "tool_call_finished";
        }
    }

    record RunCompleted(
            long runId,
            String finalText,
            int steps,
            int promptTokens,
            int completionTokens
    ) implements AgentEvent {
        @Override
        public String eventType() {
            return "run_completed";
        }
    }

    record RunFailed(long runId, RunFailureCode errorCode, String userMessage) implements AgentEvent {
        @Override
        public String eventType() {
            return "run_failed";
        }
    }
}
