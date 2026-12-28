package com.agentfoundry.gateway;

public record TokenUsage(
        int promptTokens,
        int completionTokens,
        int cachedPromptTokens
) {
    public static final TokenUsage ZERO = new TokenUsage(0, 0, 0);

    public TokenUsage(int promptTokens, int completionTokens) {
        this(promptTokens, completionTokens, 0);
    }

    public TokenUsage {
        promptTokens = Math.max(0, promptTokens);
        completionTokens = Math.max(0, completionTokens);
        cachedPromptTokens = Math.max(0, Math.min(cachedPromptTokens, promptTokens));
    }
}
