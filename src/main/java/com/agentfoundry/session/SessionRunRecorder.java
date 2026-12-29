package com.agentfoundry.session;

import com.agentfoundry.assembly.KnowledgeTrace;
import com.agentfoundry.runtime.api.AgentRunResult;
import com.agentfoundry.runtime.api.LlmMessage;
import com.agentfoundry.runtime.api.RunRecorder;
import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.ZoneOffset;

/** Bind all writes to the trusted session and run selected by the dispatcher. */
record SessionRunRecorder(long sessionId, long runId, ChatMessageMapper messages,
                          AgentRunMapper runs, ObjectMapper json) implements RunRecorder {
    @Override
    public void recordMessage(LlmMessage message) {
        var row = new ChatMessageEntity();
        row.setSessionId(sessionId);
        row.setRunId(runId);
        row.setRole(message.role().name());
        row.setContent(message.content());
        row.setReasoningContent(message.reasoningContent());
        row.setToolCallId(message.toolCallId());
        row.setToolName(message.toolName());
        row.setIsToolError(message.isToolError());
        if (!message.toolCalls().isEmpty()) row.setToolCallsJson(json.writeValueAsString(message.toolCalls()));
        messages.insert(row);
    }

    void recordKnowledgeTrace(KnowledgeTrace trace) {
        runs.updateKnowledge(runId, json.writeValueAsString(trace));
    }

    @Override
    public void recordResult(AgentRunResult result) {
        String error = result.errorMessage();
        if (error != null && error.length() > 1000) error = error.substring(0, 1000) + "...";
        runs.updateFinished(runId, result.status().name(), result.stepsCount(), result.toolCallsCount(),
                result.promptTokens(), result.completionTokens(), error, LocalDateTime.now(ZoneOffset.UTC), result.durationMs());
    }
}
