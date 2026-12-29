package com.agentfoundry.agent;

import com.agentfoundry.mcp.McpBindingSpec;

import java.math.BigDecimal;
import java.util.List;

public record AgentRuntimeSpec(
        long id,
        String name,
        String runtimeType,
        Long modelId,
        String systemPrompt,
        BigDecimal temperature,
        Integer maxTokens,
        int maxSteps,
        int runTimeoutSeconds,
        int toolResultMaxChars,
        int historyWindowSize,
        boolean enabled,
        List<Long> knowledgeBaseIds,
        String knowledgeMode,
        int knowledgeTopK,
        double knowledgeMinScore,
        int knowledgeMaxChars,
        List<McpBindingSpec> mcpBindings,
        boolean lowReasoningEffort
) {
    public AgentRuntimeSpec {
        knowledgeBaseIds = knowledgeBaseIds == null ? List.of() : List.copyOf(knowledgeBaseIds);
        knowledgeMode = knowledgeMode == null ? "AUTO" : knowledgeMode;
        mcpBindings = mcpBindings == null ? List.of() : List.copyOf(mcpBindings);
    }

    public boolean usesKnowledgeTool() {
        return "TOOL".equals(knowledgeMode) && !knowledgeBaseIds.isEmpty();
    }
}
