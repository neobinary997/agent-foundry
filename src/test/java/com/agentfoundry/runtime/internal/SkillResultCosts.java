package com.agentfoundry.runtime.internal;

import com.agentfoundry.runtime.api.LlmMessage;
import java.util.List;

/** Test bridge to the same per-message estimator as RunMetrics. */
public record SkillResultCosts(int load, int resource) {
    public static SkillResultCosts from(List<LlmMessage> results) {
        return new SkillResultCosts(ContextBudgetManager.estimateMessageTokens(results.getFirst()),
                ContextBudgetManager.estimateMessageTokens(results.getLast()));
    }
}
