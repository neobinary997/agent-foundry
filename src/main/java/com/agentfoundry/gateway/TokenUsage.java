package com.agentfoundry.gateway;

public record TokenUsage(
        int promptTokens,
        int completionTokens
) {
    public static final TokenUsage ZERO = new TokenUsage(0, 0);
}
