package com.agentfoundry.gateway;

public enum LlmProtocol {
    OPENAI,
    ANTHROPIC;

    public static LlmProtocol fromCode(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("Protocol must not be blank");
        }
        return LlmProtocol.valueOf(raw.trim().toUpperCase());
    }
}
