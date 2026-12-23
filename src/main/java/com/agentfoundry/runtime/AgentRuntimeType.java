package com.agentfoundry.runtime;

import java.util.Locale;

public enum AgentRuntimeType {
    NATIVE,
    CLAUDE_CODE_CLI,
    CODEX_CLI;

    public static AgentRuntimeType fromCode(String raw) {
        if (raw == null || raw.isBlank()) {
            return NATIVE;
        }
        return switch (raw.trim().toUpperCase(Locale.ROOT)) {
            case "NATIVE" -> NATIVE;
            case "CLAUDE_CODE_CLI" -> CLAUDE_CODE_CLI;
            case "CODEX_CLI" -> CODEX_CLI;
            default -> throw new IllegalArgumentException("不支持的执行引擎类型: " + raw);
        };
    }
}
