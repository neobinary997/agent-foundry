package com.agentfoundry.runtime;

import com.agentfoundry.gateway.LlmMessage;
import com.agentfoundry.mcp.ToolRegistry;
import com.agentfoundry.persistence.entity.AgentEntity;
import com.agentfoundry.persistence.entity.LlmModelEntity;
import com.agentfoundry.persistence.entity.LlmProviderEntity;

import java.time.LocalDateTime;
import java.util.List;

public record AgentExecutionContext(
        long runId,
        long sessionId,
        String sessionKey,
        AgentEntity agent,
        LlmModelEntity model,
        LlmProviderEntity provider,
        List<LlmMessage> historyMessages,
        String currentUserPrompt,
        String rawQuestion,
        ToolRegistry toolRegistry,
        LocalDateTime startedAt
) {
    public AgentExecutionContext {
        historyMessages = historyMessages == null ? List.of() : List.copyOf(historyMessages);
        toolRegistry = toolRegistry == null ? ToolRegistry.empty() : toolRegistry;
    }
}
