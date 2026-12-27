package com.agentfoundry.runtime;

import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.mcp.ToolRegistry;

import java.time.LocalDateTime;
import java.util.List;

public record AgentExecutionContext(
        long runId,
        long sessionId,
        String sessionKey,
        AgentRunSpec agent,
        ModelEndpoint model,
        List<LlmMessage> historyMessages,
        String currentUserPrompt,
        String rawQuestion,
        ToolRegistry toolRegistry,
        RunRecorder recorder,
        LocalDateTime startedAt
) {
    public AgentExecutionContext {
        historyMessages = historyMessages == null ? List.of() : List.copyOf(historyMessages);
        toolRegistry = toolRegistry == null ? ToolRegistry.empty() : toolRegistry;
        recorder = recorder == null ? RunRecorder.NOOP : recorder;
    }
}
