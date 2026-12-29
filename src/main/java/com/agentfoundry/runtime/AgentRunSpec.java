package com.agentfoundry.runtime;

import java.math.BigDecimal;
import java.util.List;

public record AgentRunSpec(
        long agentId,
        String systemPrompt,
        BigDecimal temperature,
        Integer maxTokens,
        int maxSteps,
        int runTimeoutSeconds,
        int toolResultMaxChars,
        List<Long> knowledgeBaseIds,
        String knowledgeMode,
        int knowledgeTopK,
        double knowledgeMinScore,
        int knowledgeMaxChars,
        boolean lowReasoningEffort
) {
    public AgentRunSpec {
        knowledgeBaseIds = knowledgeBaseIds == null ? List.of() : List.copyOf(knowledgeBaseIds);
        knowledgeMode = knowledgeMode == null ? "AUTO" : knowledgeMode;
    }

    public boolean usesKnowledgeTool() {
        return "TOOL".equals(knowledgeMode) && !knowledgeBaseIds.isEmpty();
    }
}
